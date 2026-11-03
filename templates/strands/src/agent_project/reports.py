"""The two result files written by a run: evaluation results and OpenTelemetry traces."""

from typing import Any

from pydantic import StrictBool, StrictInt, StrictStr

from agent_project.spec_model import Framework, Strict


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
