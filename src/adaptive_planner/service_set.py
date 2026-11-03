"""The service functions as one injectable bundle.

The HTTP API and the UI both receive a `Services` object, so tests can pass fakes and the
two front ends can never call different logic.
"""

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass

from adaptive_planner import services
from adaptive_planner.results import (
    CostReport,
    DiscoveryResult,
    EvalRunResult,
    GenerationResult,
    ProviderStatus,
    PublishResult,
    RunResult,
)
from adaptive_planner.schemas import (
    Framework,
    Plan,
    PlanRequest,
    Provider,
    ToolSpec,
    ValidationIssue,
)
from adaptive_planner.settings import Settings


@dataclass(frozen=True)
class Services:
    get_provider_status: Callable[[Settings], list[ProviderStatus]]
    discover_models: Callable[
        [Settings, list[Provider], Collection[Provider]], Awaitable[DiscoveryResult]
    ]
    list_tools: Callable[[Settings], list[ToolSpec]]
    create_plan: Callable[[Settings, PlanRequest], Awaitable[Plan]]
    replan: Callable[[Settings, str, str], Awaitable[Plan]]
    update_plan: Callable[[Settings, Plan], Awaitable[list[ValidationIssue]]]
    get_plan: Callable[[Settings, str], Plan]
    plan_cost: Callable[[Settings, str], Awaitable[CostReport]]
    plan_eval_cost: Callable[[Settings, str], Awaitable[CostReport]]
    generate_project: Callable[
        [Settings, str, Framework, Collection[str]], Awaitable[GenerationResult]
    ]
    generate_from_spec: Callable[[Settings, str, str], Awaitable[GenerationResult]]
    publish_project: Callable[[Settings, str, str], Awaitable[PublishResult]]
    preview_repo_name: Callable[[Settings, str], str]
    run_project: Callable[[Settings, str, str], Awaitable[RunResult]]
    run_evaluation: Callable[[Settings, str], Awaitable[EvalRunResult]]
    read_spec_text: Callable[[Settings, str], str]
    read_run_file: Callable[[Settings, str, str, str], str]


def default_services() -> Services:
    """The real service functions."""
    return Services(
        get_provider_status=services.get_provider_status,
        discover_models=services.discover_models,
        list_tools=services.list_tools,
        create_plan=services.create_plan,
        replan=services.replan,
        update_plan=services.update_plan,
        get_plan=services.get_plan,
        plan_cost=services.plan_cost,
        plan_eval_cost=services.plan_eval_cost,
        generate_project=services.generate_project,
        generate_from_spec=services.generate_from_spec,
        publish_project=services.publish_project,
        preview_repo_name=services.preview_repo_name,
        run_project=services.run_project,
        run_evaluation=services.run_evaluation,
        read_spec_text=services.read_spec_text,
        read_run_file=services.read_run_file,
    )
