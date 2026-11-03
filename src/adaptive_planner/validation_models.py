"""Validator rules about models: eligibility, effort, tier floor, cheapest adequate."""

from adaptive_planner.effort import (
    adequate_models,
    cheapest_key,
    for_providers,
    model_for_effort,
    prices_comparable,
    tier_index,
)
from adaptive_planner.errors import ConfigError
from adaptive_planner.schemas import (
    AgentSpec,
    Effort,
    ModelInfo,
    Severity,
    ValidationIssue,
)
from adaptive_planner.validation_context import Subject, ValidationContext, issue


def check_models(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    known = {(m.provider, m.id) for m in ctx.eligible}
    for agent in subject.agents:
        ref = agent.model
        if ref.provider not in subject.providers:
            issues.append(
                issue(
                    "model.provider",
                    f"Agent '{agent.name}' uses provider '{ref.provider.value}', which is not selected for this plan.",
                    agent.name,
                )
            )
        if (ref.provider, ref.id) not in known:
            issues.append(
                issue(
                    "model.ineligible",
                    f"Agent '{agent.name}' uses model '{ref.id}' ({ref.provider.value}), which is not in the eligible set.",
                    agent.name,
                )
            )
    return issues


def check_effort(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    if subject.effort is Effort.medium:
        return check_medium(subject, ctx)
    pool = for_providers(ctx.eligible, subject.providers)
    try:
        chosen = model_for_effort(subject.effort, pool, ctx.policy)
    except ConfigError as error:
        return [issue("effort.no_model", str(error))]
    return [
        issue(
            "effort.model",
            f"Effort '{subject.effort.value}' requires model '{chosen.id}' ({chosen.provider.value}) for agent '{a.name}'.",
            a.name,
        )
        for a in subject.agents
        if (a.model.provider, a.model.id) != (chosen.provider, chosen.id)
    ]


def check_medium(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    """Rules 3 (tier floor) and 4 (cheapest adequate) for medium effort."""
    issues: list[ValidationIssue] = []
    pool = for_providers(ctx.eligible, subject.providers)
    by_ref = {(m.provider, m.id): m for m in pool}
    for agent in subject.agents:
        model = by_ref.get((agent.model.provider, agent.model.id))
        if model is None:
            continue  # already reported by check_models
        floor = ctx.policy.complexity_min_tier[agent.complexity]
        if tier_index(ctx.policy, model.tier) < tier_index(ctx.policy, floor):
            issues.append(
                issue(
                    "effort.tier",
                    f"Agent '{agent.name}' has complexity '{agent.complexity.value}' and needs tier '{floor}' or higher; '{model.id}' is tier '{model.tier}'.",
                    agent.name,
                )
            )
            continue
        issues += _cheapest_adequate(
            agent, model, adequate_models(agent.complexity, pool, ctx.policy)
        )
    return issues


def _cheapest_adequate(
    agent: AgentSpec, model: ModelInfo, adequate: list[ModelInfo]
) -> list[ValidationIssue]:
    if not prices_comparable(adequate):
        return [
            issue(
                "cost.unverifiable",
                f"Cannot verify cost optimality for agent '{agent.name}' (unknown or mixed-currency prices).",
                agent.name,
                Severity.warning,
            )
        ]
    key = cheapest_key(adequate)
    best = min(adequate, key=key)
    if key(model)[0] > key(best)[0] and not agent.upgrade_justification:
        return [
            issue(
                "cost.upgrade",
                f"Agent '{agent.name}' uses '{model.id}' but '{best.id}' is adequate and cheaper. Choose it or set upgrade_justification.",
                agent.name,
            )
        ]
    return []
