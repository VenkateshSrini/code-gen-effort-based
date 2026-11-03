"""Effort rules (section 11): deterministic model choice. No LLM involved."""

from collections.abc import Callable

from adaptive_planner.errors import ConfigError
from adaptive_planner.files import Policy
from adaptive_planner.schemas import (
    Complexity,
    Effort,
    ModelInfo,
    ModelRef,
    Plan,
    Provider,
)

SortKey = Callable[[ModelInfo], tuple[float, str, str]]


def total_price(model: ModelInfo) -> float | None:
    """Input plus output price per million tokens, or None when either is unknown."""
    if model.input_price_per_mtok is None or model.output_price_per_mtok is None:
        return None
    return model.input_price_per_mtok + model.output_price_per_mtok


def prices_comparable(models: list[ModelInfo]) -> bool:
    """True when every price is known and all share one currency."""
    return all(total_price(m) is not None for m in models) and (
        len({m.currency for m in models}) <= 1
    )


def cheapest_key(models: list[ModelInfo]) -> SortKey:
    """Lowest total price; if prices are unknown or mixed, lowest rank. Ties: provider, id."""
    if prices_comparable(models):
        return lambda m: (total_price(m) or 0.0, m.provider.value, m.id)
    return lambda m: (float(m.rank), m.provider.value, m.id)


def cheapest_model(models: list[ModelInfo]) -> ModelInfo:
    return min(models, key=cheapest_key(models))


def strongest_model(models: list[ModelInfo]) -> ModelInfo:
    """Highest rank; ties by provider then id."""
    return min(models, key=lambda m: (-m.rank, m.provider.value, m.id))


def allowed_models(
    effort: Effort, eligible: list[ModelInfo], policy: Policy
) -> list[ModelInfo]:
    """Eligible models whose tier the effort allows (medium allows every tier)."""
    if effort is Effort.medium:
        return list(eligible)
    tiers = policy.effort_tiers[effort]
    return [m for m in eligible if m.tier in tiers]


def model_for_effort(
    effort: Effort, eligible: list[ModelInfo], policy: Policy
) -> ModelInfo:
    """The code-assigned model for `low` or `high`. Raises ConfigError if none allowed."""
    if effort is Effort.medium:
        raise ValueError("medium effort: the planner chooses, code only checks")
    allowed = allowed_models(effort, eligible, policy)
    if not allowed:
        providers = sorted({m.provider.value for m in eligible}) or ["(none)"]
        raise ConfigError(
            f"No eligible model for effort '{effort.value}' in providers "
            f"{', '.join(providers)}: allowed tiers are "
            f"{', '.join(policy.effort_tiers[effort])}. Add such models to the "
            f".models files or choose another effort."
        )
    return cheapest_model(allowed) if effort is Effort.low else strongest_model(allowed)


def tier_index(policy: Policy, tier: str) -> int:
    return policy.tiers.index(tier)


def adequate_models(
    complexity: Complexity, eligible: list[ModelInfo], policy: Policy
) -> list[ModelInfo]:
    """Models whose tier is at or above the minimum tier for the complexity."""
    minimum = tier_index(policy, policy.complexity_min_tier[complexity])
    return [m for m in eligible if tier_index(policy, m.tier) >= minimum]


def for_providers(
    eligible: list[ModelInfo], providers: list[Provider]
) -> list[ModelInfo]:
    return [m for m in eligible if m.provider in providers]


def describe_effort(effort: Effort, policy: Policy) -> str:
    """One-line rule shown in the UI and written into the plan notes."""
    if effort is Effort.low:
        tiers = ", ".join(policy.effort_tiers[Effort.low])
        return f"low: every agent gets the cheapest model in tiers [{tiers}]."
    if effort is Effort.high:
        tiers = ", ".join(policy.effort_tiers[Effort.high])
        return f"high: every agent gets the strongest model in tiers [{tiers}]."
    return "medium: the planner picks the cheapest adequate model per agent."


def assign_models_for_effort(
    plan: Plan, eligible: list[ModelInfo], policy: Policy
) -> Plan:
    """Overwrite every agent's model for `low` and `high`; leave `medium` untouched."""
    note = describe_effort(plan.effort, policy)
    notes = plan.notes if note in plan.notes else f"{plan.notes}\n{note}".strip()
    if plan.effort is Effort.medium:
        return plan.model_copy(update={"notes": notes})
    chosen = model_for_effort(
        plan.effort, for_providers(eligible, plan.providers), policy
    )
    ref = ModelRef(provider=chosen.provider, id=chosen.id)
    agents = [a.model_copy(update={"model": ref}) for a in plan.agents]
    return plan.model_copy(update={"agents": agents, "notes": notes})
