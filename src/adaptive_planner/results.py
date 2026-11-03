"""Results and reports returned by the services and written to files."""

from typing import Annotated, Any

from pydantic import Field, StrictBool, StrictInt, StrictStr

from adaptive_planner.schemas import (
    Framework,
    ModelInfo,
    ProjectSpec,
    Provider,
    Strict,
)


class CostLine(Strict):
    agent: StrictStr
    currency: StrictStr | None
    cost: float | None  # None => price unknown


class CostReport(Strict):
    lines: list[CostLine]
    totals: dict[str, float]  # per currency, never mixed
    partial: bool


class EvalCaseResult(Strict):
    name: StrictStr
    repetition: StrictInt
    scores: dict[str, float]
    passed: StrictBool
    reasons: list[StrictStr]
    tools_used: list[StrictStr]
    output_excerpt: StrictStr


class EvalSummary(Strict):
    pass_rate: float
    threshold: float
    passed: StrictBool


class EvalReport(Strict):
    framework: Framework
    framework_version: StrictStr
    judge_model: StrictStr
    started_at: StrictStr
    cases: list[EvalCaseResult]
    summary: EvalSummary


class OtelDump(Strict):
    framework: Framework
    run_id: StrictStr
    spans: list[dict[str, Any]]  # JSON-serializable span dicts


class ProviderStatus(Strict):
    """Booleans and variable names only; never secret values."""

    provider: Provider
    enabled: StrictBool  # a `.models` file exists for it
    credentials_present: StrictBool
    missing_credentials: list[StrictStr]


class TemplateReport(Strict):
    framework: Framework
    passed: StrictBool
    failures: list[StrictStr]  # every failed check, one line or block each
    supported_providers: list[Provider]
    manifest_written: StrictBool


class ProviderDiscovery(Strict):
    provider: Provider
    eligible: list[ModelInfo]
    unclassified: list[
        StrictStr
    ]  # in the API list, not in .models; never auto-selected
    stale: list[StrictStr]  # in .models, not in the API list; excluded
    models_file_only: StrictBool  # True when the API list was not used


class DiscoveryResult(Strict):
    providers: list[ProviderDiscovery]

    def eligible(self) -> list[ModelInfo]:
        return [m for p in self.providers for m in p.eligible]


class GenerationCheck(Strict):
    name: StrictStr
    passed: StrictBool
    detail: StrictStr


class GenerationResult(Strict):
    project_dir: StrictStr
    spec_file: StrictStr
    framework: Framework
    stubbed_tools: list[StrictStr]
    checks: list[GenerationCheck]
    commands: list[
        StrictStr
    ]  # exact commands to run, validate and evaluate the project

    def ok(self) -> bool:
        return all(c.passed for c in self.checks)


class RunResult(Strict):
    run_id: StrictStr
    output: StrictStr
    output_file: StrictStr
    otel_file: StrictStr | None
    exit_code: StrictInt


class EvalRunResult(Strict):
    run_id: StrictStr
    evaluation_file: StrictStr
    otel_file: StrictStr
    pass_rate: float
    threshold: float
    passed: StrictBool


class PublishResult(Strict):
    repo_name: StrictStr
    repo_url: StrictStr
    owner: StrictStr
    visibility: StrictStr
    branch: StrictStr


SPEC_SCHEMA_FILENAME = "spec.schema.json"
EVAL_SCHEMA_FILENAME = "eval_report.schema.json"
OTEL_SCHEMA_FILENAME = "otel_dump.schema.json"


def export_json_schemas() -> dict[str, dict[str, Any]]:
    """JSON Schemas of ProjectSpec (`spec.schema.json`), EvalReport and OtelDump."""
    return {
        SPEC_SCHEMA_FILENAME: ProjectSpec.model_json_schema(),
        EVAL_SCHEMA_FILENAME: EvalReport.model_json_schema(),
        OTEL_SCHEMA_FILENAME: OtelDump.model_json_schema(),
    }


# ---- request bodies of the HTTP API ----


class DiscoverRequest(Strict):
    providers: Annotated[list[Provider], Field(min_length=1)]
    models_only: list[Provider] = Field(
        default_factory=list
    )  # explicit, off by default


class ReplanRequest(Strict):
    feedback: StrictStr


class GenerateRequest(Strict):
    framework: Framework
    approved_tools: list[StrictStr] = Field(default_factory=list)


class PublishRequest(Strict):
    repo_name: StrictStr  # the exact name the user confirmed


class RunRequest(Strict):
    user_input: StrictStr


class SpecUpload(Strict):
    spec_text: StrictStr
    filename: StrictStr
