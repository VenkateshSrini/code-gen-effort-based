"""Shared test factories (plain functions)."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from adaptive_planner.draft import DraftAgent, DraftEvalCase, NameValue, PlanDraft
from adaptive_planner.files import load_policy
from adaptive_planner.providers.base import Adapter, ChatClient
from adaptive_planner.schemas import (
    AgentSpec,
    Complexity,
    Effort,
    Estimate,
    EvalCase,
    EvalKind,
    ModelInfo,
    ModelRef,
    Plan,
    Provider,
    Topology,
)
from adaptive_planner.settings import Settings
from adaptive_planner.validation import ValidationContext
from tests.conftest import CONFIG


def write_models_file(
    settings: Settings, provider: Provider, entries: list[dict[str, Any]]
) -> Path:
    """Write `<provider>.models`. Entry keys: id, tier, rank, in, out, enabled."""
    lines = [f"provider: {provider.value}", "models:"]
    for e in entries:
        lines += [
            f"  - id: '{e['id']}'",  # quoted: bare off/no/on are YAML booleans
            f"    tier: {e.get('tier', 'small')}",
            f"    rank: {e.get('rank', 1)}",
            "    context_window: null",
            "    max_output_tokens: null",
            f"    input_price_per_mtok: {e.get('in', 'null')}",
            f"    output_price_per_mtok: {e.get('out', 'null')}",
            "    currency: USD",
            f"    enabled: {str(e.get('enabled', True)).lower()}",
        ]
    path = settings.models_dir / f"{provider.value}.models"
    path.write_text("\n".join(lines) + "\n")
    return path


def fake_adapter(
    provider: Provider,
    ids: list[str] | Callable[[Settings], Awaitable[list[str]]],
    listing: bool = True,
    client: ChatClient | None = None,
) -> Adapter:
    """A fake provider: scripted model ids and (optionally) a fake chat client."""

    async def list_ids(settings: Settings) -> list[str]:
        return ids if isinstance(ids, list) else await ids(settings)

    def make(settings: Settings, model_id: str) -> ChatClient:
        if client is None:
            raise AssertionError("this fake adapter never builds a client")
        return client

    return Adapter(
        provider, listing, ("openai_api_key",), ("openai_api_key",), list_ids, make
    )


# ---- domain object factories (fake model ids only) ----


def model_info(
    id: str = "fake-small-1",
    tier: str = "small",
    rank: int = 1,
    provider: Provider = Provider.openai,
    inp: float | None = None,
    out: float | None = None,
    currency: str = "USD",
) -> ModelInfo:
    return ModelInfo(
        provider=provider,
        id=id,
        tier=tier,
        rank=rank,
        context_window=None,
        max_output_tokens=None,
        input_price_per_mtok=inp,
        output_price_per_mtok=out,
        currency=currency,
        enabled=True,
    )


def agent_spec(
    name: str = "main",
    model: str = "fake-small-1",
    provider: Provider = Provider.openai,
    complexity: Complexity = Complexity.low,
    tools: list[str] | None = None,
    inputs: list[str] | None = None,
    template: str = "Do {task}",
    calls: int = 1,
    tokens_in: int = 1000,
    tokens_out: int = 500,
    upgrade: str | None = None,
) -> AgentSpec:
    return AgentSpec(
        name=name,
        role="r",
        system_prompt="s",
        user_prompt_template=template,
        inputs=["task"] if inputs is None else inputs,
        tools=tools or [],
        complexity=complexity,
        model=ModelRef(provider=provider, id=model),
        model_rationale="why",
        upgrade_justification=upgrade,
        estimate=Estimate(
            calls_per_run=calls,
            input_tokens_per_call=tokens_in,
            output_tokens_per_call=tokens_out,
        ),
    )


def eval_case(name: str = "c", **input: str) -> EvalCase:
    return EvalCase(
        name=name,
        input=input or {"task": "x"},
        kinds=[EvalKind.output_rubric],
        rubric="ok",
    )


def make_plan(agents: list[AgentSpec] | None = None, **overrides: Any) -> Plan:
    values: dict[str, Any] = {
        "plan_id": "p1",
        "project_name": "demo",
        "providers": [Provider.openai],
        "effort": Effort.medium,
        "topology": Topology.orchestrator_worker,
        "topology_justification": "j",
        "agents": agents or [agent_spec()],
        "entry_agent": (agents or [agent_spec()])[0].name,
        "eval_cases": [eval_case("c1"), eval_case("c2")],
    }
    return Plan(**{**values, **overrides})


def context(
    eligible: list[ModelInfo] | None = None,
    tools: frozenset[str] = frozenset(),
    min_cases: int = 2,
    supported: frozenset[Provider] | None = None,
) -> ValidationContext:
    return ValidationContext(
        eligible=eligible or [model_info()],
        policy=load_policy(CONFIG / "policy.yaml"),
        registry_tool_names=tools,
        eval_min_cases=min_cases,
        supported_providers=supported,
    )


def draft(model_id: str = "fake-small-1", name: str = "main") -> PlanDraft:
    return PlanDraft(
        topology=Topology.orchestrator_worker,
        topology_justification="one agent is enough",
        agents=[
            DraftAgent(
                name=name,
                role="summarizer",
                system_prompt="You summarize.",
                user_prompt_template="Summarize {task}",
                inputs=["task"],
                tools=[],
                complexity=Complexity.low,
                provider=Provider.openai,
                model_id=model_id,
                model_rationale="cheap is enough",
                upgrade_justification=None,
                calls_per_run=1,
                input_tokens_per_call=1000,
                output_tokens_per_call=300,
            )
        ],
        entry_agent=name,
        merge_step=None,
        proposed_tools=[],
        eval_cases=[
            DraftEvalCase(
                name=f"case{i}",
                input=[NameValue(name="task", value="text")],
                expected_output=None,
                rubric="short and accurate",
                expected_tools=[],
                kinds=[EvalKind.output_rubric],
            )
            for i in (1, 2)
        ],
        notes="",
    )
