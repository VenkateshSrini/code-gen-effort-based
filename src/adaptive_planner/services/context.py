"""Everything a service needs to plan, validate or price: loaded once per call."""

from collections.abc import Collection
from dataclasses import dataclass

from adaptive_planner.discovery import discover_models
from adaptive_planner.files import Policy, load_policy, load_tool_registry
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import ModelInfo, Provider, ToolSpec
from adaptive_planner.settings import Settings
from adaptive_planner.validation_context import ValidationContext


@dataclass(frozen=True)
class PlanningContext:
    eligible: list[ModelInfo]
    policy: Policy
    registry: list[ToolSpec]
    validation: ValidationContext


async def load_context(
    settings: Settings,
    providers: list[Provider],
    adapters: dict[Provider, Adapter] = ADAPTERS,
    models_only: Collection[Provider] = (),
    supported_providers: frozenset[Provider] | None = None,
) -> PlanningContext:
    discovery = await discover_models(settings, providers, models_only, adapters)
    policy = load_policy(settings.policy_path)
    registry = load_tool_registry(settings.tools_registry_path)
    eligible = discovery.eligible()
    validation = ValidationContext(
        eligible=eligible,
        policy=policy,
        registry_tool_names=frozenset(t.name for t in registry),
        eval_min_cases=settings.eval_min_cases,
        supported_providers=supported_providers,
    )
    return PlanningContext(eligible, policy, registry, validation)
