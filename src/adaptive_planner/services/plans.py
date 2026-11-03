"""Plan services: create, re-plan, validate, update and price plans (section 9.1)."""

import uuid

from adaptive_planner import cost as cost_math
from adaptive_planner.effort import (
    assign_models_for_effort,
    for_providers,
    strongest_model,
)
from adaptive_planner.errors import ConfigError, PlanValidationError
from adaptive_planner.files import load_eval_cases
from adaptive_planner.manifest import read_manifest
from adaptive_planner.planner import (
    PlannerServices,
    format_issues,
    load_planner_prompt,
    make_planner_agent,
    make_planner_tools,
    run_planner,
    select_planner_model,
)
from adaptive_planner.planner_context import (
    build_context_block,
    build_user_message,
    models_table,
)
from adaptive_planner.providers import ADAPTERS, validate_credentials
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import CostReport
from adaptive_planner.schemas import (
    EvalCase,
    ModelRef,
    Plan,
    PlanRequest,
    Provider,
    ValidationIssue,
)
from adaptive_planner.services.context import PlanningContext, load_context
from adaptive_planner.services.state import StoredPlan, load_plan, save_plan
from adaptive_planner.settings import Settings
from adaptive_planner.validation import has_errors, validate


def planner_services(pctx: PlanningContext) -> PlannerServices:
    """The planner's tools use the very same pure functions the service layer uses."""
    return PlannerServices(
        list_tools=lambda: pctx.registry,
        models_summary=lambda: models_table(pctx.eligible),
        validate=lambda plan: validate(plan, pctx.validation),
        assign=lambda plan: assign_models_for_effort(plan, pctx.eligible, pctx.policy),
        cost=lambda plan: cost_math.estimate_cost(plan.agents, pctx.eligible),
    )


def _extra_cases(settings: Settings) -> list[EvalCase]:
    """User-supplied cases from EVAL_CASES_PATH (a YAML list), if configured."""
    if settings.eval_cases_path is None:
        return []
    return load_eval_cases(settings.eval_cases_path)


def _add_extra_cases(settings: Settings, plan: Plan, pctx: PlanningContext) -> Plan:
    extra = _extra_cases(settings)
    taken = {c.name for c in plan.eval_cases}
    clash = sorted(taken & {c.name for c in extra})
    if clash:
        raise ConfigError(
            f"Eval case names from EVAL_CASES_PATH clash with the plan's: {', '.join(clash)}."
        )
    merged = plan.model_copy(update={"eval_cases": [*plan.eval_cases, *extra]})
    issues = validate(merged, pctx.validation)
    if has_errors(issues):
        raise PlanValidationError(
            "The plan is invalid with the cases from EVAL_CASES_PATH:\n"
            + format_issues(issues)
        )
    return merged


def _first_message(
    settings: Settings,
    request: PlanRequest,
    pctx: PlanningContext,
    feedback: str | None,
    previous: Plan | None,
) -> str:
    block = build_context_block(
        request,
        for_providers(pctx.eligible, request.providers),
        pctx.registry,
        pctx.policy,
        settings.eval_min_cases,
        _extra_cases(settings),
    )
    return build_user_message(block, feedback, previous)


async def _plan(
    settings: Settings,
    request: PlanRequest,
    plan_id: str,
    adapters: dict[Provider, Adapter],
    feedback: str | None = None,
    previous: Plan | None = None,
) -> Plan:
    """The one planning flow behind both `create_plan` and `replan`."""
    providers = list(dict.fromkeys([*request.providers, settings.planner_provider]))
    validate_credentials(settings, providers, adapters)
    pctx = await load_context(settings, providers, adapters)
    planner_model, reason = select_planner_model(settings, pctx.eligible)
    first_message = _first_message(settings, request, pctx, feedback, previous)
    services = planner_services(pctx)
    agent = make_planner_agent(
        settings,
        planner_model.id,
        load_planner_prompt(settings.planner_prompt_path),
        make_planner_tools(request, plan_id, services),
        adapters,
    )
    plan = await run_planner(
        agent,
        request,
        plan_id,
        services,
        first_message,
        settings.plan_max_retries,
        settings.request_timeout_seconds,
    )
    plan = _add_extra_cases(settings, plan, pctx)
    note = (
        f"Planner model: {planner_model.id} ({planner_model.provider.value}), {reason}."
    )
    plan = plan.model_copy(update={"notes": f"{plan.notes}\n{note}".strip()})
    save_plan(settings, StoredPlan(request=request, plan=plan))
    return plan


async def create_plan(
    settings: Settings,
    request: PlanRequest,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> Plan:
    return await _plan(settings, request, uuid.uuid4().hex, adapters)


async def replan(
    settings: Settings,
    plan_id: str,
    feedback: str,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> Plan:
    stored = load_plan(settings, plan_id)
    return await _plan(
        settings, stored.request, plan_id, adapters, feedback, stored.plan
    )


def _supported(settings: Settings, plan: Plan) -> frozenset[Provider] | None:
    """Validator rule 10: providers the chosen framework's verified template supports."""
    if plan.framework is None:
        return None
    manifest = read_manifest(settings.templates_dir / plan.framework.value)
    return frozenset(manifest.supported_providers)


async def validate_plan(
    settings: Settings,
    plan: Plan,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> list[ValidationIssue]:
    pctx = await load_context(
        settings,
        plan.providers,
        adapters,
        supported_providers=_supported(settings, plan),
    )
    return validate(plan, pctx.validation)


async def update_plan(
    settings: Settings,
    plan: Plan,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> list[ValidationIssue]:
    """Save an edited plan only if it has no errors. Returns all issues either way."""
    stored = load_plan(settings, plan.plan_id)  # raises PlanNotFoundError if unknown
    issues = await validate_plan(settings, plan, adapters)
    if not has_errors(issues):
        save_plan(settings, StoredPlan(request=stored.request, plan=plan))
    return issues


async def estimate_cost(
    settings: Settings,
    plan: Plan,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> CostReport:
    pctx = await load_context(settings, plan.providers, adapters)
    return cost_math.estimate_cost(plan.agents, pctx.eligible)


def select_judge(
    settings: Settings, plan: Plan, pctx: PlanningContext
) -> ModelRef | None:
    """A6: EVAL_JUDGE_* override (both or neither), else the highest-rank plan-provider model."""
    if bool(settings.eval_judge_provider) != bool(settings.eval_judge_model_id):
        raise ConfigError(
            "Set both EVAL_JUDGE_PROVIDER and EVAL_JUDGE_MODEL_ID in .env, or neither."
        )
    if settings.eval_judge_provider and settings.eval_judge_model_id:
        return ModelRef(
            provider=settings.eval_judge_provider, id=settings.eval_judge_model_id
        )
    pool = for_providers(pctx.eligible, plan.providers)
    if not pool:
        return None
    best = strongest_model(pool)
    return ModelRef(provider=best.provider, id=best.id)


async def eval_context(
    settings: Settings, plan: Plan, adapters: dict[Provider, Adapter]
) -> tuple[PlanningContext, ModelRef | None]:
    """The planning context (plan providers plus any judge override) and the judge model."""
    providers = list(plan.providers)
    if settings.eval_judge_provider:
        providers.append(settings.eval_judge_provider)
    pctx = await load_context(settings, list(dict.fromkeys(providers)), adapters)
    return pctx, select_judge(settings, plan, pctx)


async def estimate_eval_cost(
    settings: Settings,
    plan: Plan,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> CostReport:
    """Shown before the user confirms a (paid) evaluation run."""
    pctx, judge = await eval_context(settings, plan, adapters)
    return cost_math.estimate_eval_cost(
        plan.agents, plan.eval_cases, settings.eval_repetitions, pctx.eligible, judge
    )


def get_plan(settings: Settings, plan_id: str) -> Plan:
    return load_plan(settings, plan_id).plan


async def plan_cost(
    settings: Settings, plan_id: str, adapters: dict[Provider, Adapter] = ADAPTERS
) -> CostReport:
    return await estimate_cost(settings, get_plan(settings, plan_id), adapters)


async def plan_eval_cost(
    settings: Settings, plan_id: str, adapters: dict[Provider, Adapter] = ADAPTERS
) -> CostReport:
    return await estimate_eval_cost(settings, get_plan(settings, plan_id), adapters)
