"""Fake services (canned results) shared by the API and UI tests."""

from collections.abc import Awaitable, Callable
from typing import Any

from adaptive_planner.results import (
    CostReport,
    DiscoveryResult,
    EvalRunResult,
    GenerationCheck,
    GenerationResult,
    ProviderStatus,
    PublishResult,
    RunResult,
)
from adaptive_planner.schemas import Framework, Provider, ToolSpec, ValidationIssue
from adaptive_planner.service_set import Services
from tests.factories import make_plan

PLAN = make_plan()


GENERATION = GenerationResult(
    project_dir="out/demo",
    spec_file="out/demo/spec.yaml",
    framework=Framework.maf,
    stubbed_tools=[],
    checks=[GenerationCheck(name="code compiles", passed=True, detail="ok")],
    commands=["cd out/demo"],
)


def async_value(value: Any) -> Callable[..., Awaitable[Any]]:
    async def call(*args: object) -> Any:
        return value

    return call


def fake_services() -> Services:
    return Services(
        get_provider_status=lambda s: [
            ProviderStatus(
                provider=Provider.openai,
                enabled=True,
                credentials_present=False,
                missing_credentials=["OPENAI_API_KEY"],
            )
        ],
        discover_models=async_value(DiscoveryResult(providers=[])),
        list_tools=lambda s: [
            ToolSpec(name="lookup", description="d", input_schema={})
        ],
        create_plan=async_value(PLAN),
        replan=async_value(PLAN),
        update_plan=async_value([ValidationIssue(code="x.y", message="m")]),
        get_plan=lambda s, plan_id: PLAN,
        plan_cost=async_value(CostReport(lines=[], totals={"USD": 0.5}, partial=False)),
        plan_eval_cost=async_value(CostReport(lines=[], totals={}, partial=False)),
        generate_project=async_value(GENERATION),
        generate_from_spec=async_value(GENERATION),
        publish_project=async_value(
            PublishResult(
                repo_name="demo-1",
                repo_url="https://github.example/o/demo-1",
                owner="o",
                visibility="private",
                branch="main",
            )
        ),
        preview_repo_name=lambda s, name: "demo-1",
        run_project=async_value(
            RunResult(
                run_id="abc",
                output="hello",
                output_file="o.txt",
                otel_file=None,
                exit_code=0,
            )
        ),
        run_evaluation=async_value(
            EvalRunResult(
                run_id="abc",
                evaluation_file="e.json",
                otel_file="t.json",
                pass_rate=1.0,
                threshold=0.7,
                passed=True,
            )
        ),
        read_spec_text=lambda s, plan_id: "spec_version: 1\n",
        read_run_file=lambda s, plan_id, run_id, kind: f'{{"kind": "{kind}"}}',
    )
