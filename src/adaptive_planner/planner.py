"""The planner: a plain MAF `Agent` whose client is the only provider-specific part.

Structured output is requested with `options={"response_format": PlanDraft}`; the
parsed object is `response.value`. Tools are plain functions that call the service
layer (injected as `PlannerServices`, wired in `services/`).
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_framework import Agent, FunctionTool, Message, tool
from pydantic import ValidationError

from adaptive_planner.draft import PlanDraft, plan_from_draft
from adaptive_planner.effort import strongest_model
from adaptive_planner.errors import ConfigError, PlanValidationError, ProviderError
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import CostReport
from adaptive_planner.schemas import (
    ModelInfo,
    Plan,
    PlanRequest,
    Provider,
    Severity,
    ToolSpec,
    ValidationIssue,
)
from adaptive_planner.settings import Settings
from adaptive_planner.validation import has_errors
from adaptive_planner.validation_context import issue

logger = logging.getLogger(__name__)

PLANNER_NAME = "planner"


@dataclass(frozen=True)
class PlannerServices:
    """The service-layer functions the planner and its tools call (all in-process)."""

    list_tools: Callable[[], list[ToolSpec]]
    models_summary: Callable[[], str]
    validate: Callable[[Plan], list[ValidationIssue]]
    assign: Callable[[Plan], Plan]  # code-assigned models for low/high effort
    cost: Callable[[Plan], CostReport]


def select_planner_model(
    settings: Settings, eligible: list[ModelInfo]
) -> tuple[ModelInfo, str]:
    """Explicit PLANNER_MODEL_ID if eligible, else the highest-rank model. Returns the reason."""
    pool = [m for m in eligible if m.provider is settings.planner_provider]
    if settings.planner_model_id:
        for model in pool:
            if model.id == settings.planner_model_id:
                return model, "set by PLANNER_MODEL_ID"
        raise ConfigError(
            f"PLANNER_MODEL_ID '{settings.planner_model_id}' is not an eligible model of "
            f"provider '{settings.planner_provider.value}'. Fix it in .env."
        )
    if not pool:
        raise ConfigError(
            f"No eligible model for the planner provider "
            f"'{settings.planner_provider.value}'. Check its .models file."
        )
    return strongest_model(pool), "highest-rank eligible model of the planner provider"


def load_planner_prompt(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{path}: cannot read planner prompt ({error}).") from None


def format_issues(issues: list[ValidationIssue]) -> str:
    return "\n".join(f"- [{i.severity.value}] {i.code}: {i.message}" for i in issues)


def evaluate_draft(
    draft: PlanDraft, request: PlanRequest, plan_id: str, services: PlannerServices
) -> tuple[Plan | None, list[ValidationIssue]]:
    """Draft -> Plan -> code-assigned models -> validation. The single check used everywhere."""
    try:
        plan = services.assign(plan_from_draft(draft, request, plan_id))
    except (ValidationError, ValueError) as error:
        return None, [issue("draft.invalid", f"The draft is not a valid plan: {error}")]
    except ConfigError as error:
        return None, [issue("effort.no_model", str(error))]
    return plan, services.validate(plan)


def evaluate_tool_draft(
    raw: object, request: PlanRequest, plan_id: str, services: PlannerServices
) -> tuple[Plan | None, list[ValidationIssue]]:
    """MAF passes nested-model tool arguments as plain dicts, so validate them here."""
    try:
        draft = PlanDraft.model_validate(raw)
    except ValidationError as error:
        return None, [
            issue("draft.invalid", f"The draft does not match the schema: {error}")
        ]
    return evaluate_draft(draft, request, plan_id, services)


def make_planner_tools(
    request: PlanRequest, plan_id: str, services: PlannerServices
) -> list[FunctionTool]:
    """Plain functions registered with the MAF agent. They call the service layer."""

    @tool
    def list_tools() -> str:
        """List the tools in the registry (name, description, input schema)."""
        tools = services.list_tools()
        return "\n".join(t.model_dump_json() for t in tools) or "(empty)"

    @tool
    def discover_models() -> str:
        """Summarize the eligible models, tiers and prices."""
        return services.models_summary()

    @tool
    def validate_plan(draft: PlanDraft) -> str:
        """Validate a draft plan. Returns OK or the list of problems to fix."""
        _, issues = evaluate_tool_draft(draft, request, plan_id, services)
        return format_issues(issues) or "OK"

    @tool
    def estimate_cost(draft: PlanDraft) -> str:
        """Estimate the cost of a draft plan (estimate only, deterministic math)."""
        plan, issues = evaluate_tool_draft(draft, request, plan_id, services)
        if plan is None:
            return format_issues(issues)
        report = services.cost(plan)
        partial = " (partial: some prices unknown)" if report.partial else ""
        return f"totals per currency: {report.totals}{partial}"

    return [list_tools, discover_models, validate_plan, estimate_cost]


def make_planner_agent(
    settings: Settings,
    model_id: str,
    instructions: str,
    tools: list[FunctionTool],
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> Agent:
    """Only the client differs by provider; the agent is always `agent_framework.Agent`."""
    client = adapters[settings.planner_provider].make_maf_chat_client(
        settings, model_id
    )
    return Agent(client, instructions, name=PLANNER_NAME, tools=tools)


async def _ask(
    agent: Agent, messages: list[Message], timeout: float
) -> tuple[PlanDraft | None, str]:
    """One model call. Returns the parsed draft (or None) and the raw text."""
    try:
        response = await asyncio.wait_for(
            agent.run(messages, options={"response_format": PlanDraft}), timeout
        )
    except TimeoutError:
        raise ProviderError(
            "The planner model timed out. Try again or raise REQUEST_TIMEOUT_SECONDS."
        ) from None
    except Exception as error:  # noqa: BLE001  # SDK errors vary; never echo their text (may hold keys)
        logger.warning("Planner call failed: %s", type(error).__name__)
        raise ProviderError(
            f"The planner model call failed ({type(error).__name__}). Check credentials and network."
        ) from None
    try:
        value = response.value
    except (ValidationError, ValueError):
        return None, response.text
    return (value if isinstance(value, PlanDraft) else None), response.text


async def run_planner(
    agent: Agent,
    request: PlanRequest,
    plan_id: str,
    services: PlannerServices,
    first_message: str,
    max_retries: int,
    timeout: float,
) -> Plan:
    """Ask, validate, and feed errors back, up to `max_retries` re-plans (one implementation)."""
    messages = [Message(role="user", contents=[first_message])]
    issues: list[ValidationIssue] = []
    for _ in range(max_retries + 1):
        draft, raw = await _ask(agent, messages, timeout)
        if draft is None:
            issues = [
                issue(
                    "draft.invalid",
                    "The reply was not valid structured output for the plan schema.",
                )
            ]
        else:
            plan, issues = evaluate_draft(draft, request, plan_id, services)
            if plan is not None and not has_errors(issues):
                return plan
        errors = [i for i in issues if i.severity is Severity.error]
        feedback = (
            "Fix these problems and return the full corrected plan:\n"
            + format_issues(errors)
        )
        messages += [
            Message(role="assistant", contents=[raw]),
            Message(role="user", contents=[feedback]),
        ]
    raise PlanValidationError(
        "The planner could not produce a valid plan:\n" + format_issues(issues)
    )
