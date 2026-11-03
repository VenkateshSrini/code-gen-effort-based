"""Evaluation with Strands Evals and an explicit judge model.

`OutputEvaluator` would use its own default judge if no model were given, so the judge model
is always passed in. Each (case, repetition) is one small Experiment so its spans are tagged
with the case name.
"""

import importlib.metadata
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from strands.models.model import Model
from strands_evals import Case, Experiment
from strands_evals.evaluators import OutputEvaluator, ToolCalled

from agent_project import providers
from agent_project.agents import TopologyRun, run_traced
from agent_project.errors import ConfigError
from agent_project.redaction import redact
from agent_project.reports import EvalCaseResult, EvalReport, EvalSummary
from agent_project.settings import Settings, load_settings, require_credentials, secret_values
from agent_project.spec_model import EvalCase, EvalKind, Framework, ProjectSpec
from agent_project.telemetry import capture_spans
from agent_project.tool_loader import Tool, resolve_tools

logger = logging.getLogger(__name__)

FRAMEWORK = Framework.strands
FRAMEWORK_PACKAGE = "strands-agents"
RUBRIC_CHECK = "output_rubric"
RUBRIC_EVALUATOR = "OutputEvaluator"  # Strands' class name, as reported on each result row
TOOL_CHECK = "tool_called"


def build_evaluators(case: EvalCase, judge_model: Model | None) -> list[Any]:
    evaluators: list[Any] = []
    if EvalKind.output_rubric in case.kinds:
        if not case.rubric:
            raise ConfigError(f"Eval case '{case.name}' uses output_rubric but has no rubric.")
        evaluators.append(OutputEvaluator(rubric=case.rubric, model=judge_model))
    if EvalKind.tool_trajectory in case.kinds:
        if not case.expected_tools:
            raise ConfigError(f"Eval case '{case.name}' uses tool_trajectory but lists no tools.")
        evaluators += [ToolCalled(tool_name=name) for name in case.expected_tools]
    return evaluators


def to_case_result(
    case: EvalCase,
    repetition: int,
    report: Any,
    run: TopologyRun,
    threshold: float,
) -> EvalCaseResult:
    """The ONE place native Strands results become our neutral result format."""
    scores: dict[str, float] = {}
    tools = iter(case.expected_tools)
    for row, score in zip(report.cases, report.scores, strict=True):
        if row.get("evaluator") == RUBRIC_EVALUATOR:
            scores[RUBRIC_CHECK] = float(score)
        else:
            scores[f"{TOOL_CHECK}:{next(tools, '')}"] = float(score)
    return EvalCaseResult(
        name=case.name,
        repetition=repetition,
        scores=scores,
        passed=bool(scores) and all(s >= threshold for s in scores.values()),
        reasons=[str(r) for r in report.reasons],
        tools_used=run.tool_calls,
        output_excerpt=run.output,
    )


def failed_result(case: EvalCase, repetition: int, reason: str) -> EvalCaseResult:
    return EvalCaseResult(
        name=case.name,
        repetition=repetition,
        scores={},
        passed=False,
        reasons=[reason],
        tools_used=[],
        output_excerpt="",
    )


def _query(case: EvalCase) -> str:
    return "\n".join(f"{key}: {value}" for key, value in case.input.items())


async def _evaluate_once(
    spec: ProjectSpec,
    case: EvalCase,
    repetition: int,
    settings: Settings,
    judge_model: Model | None,
    tools: Mapping[str, Tool],
) -> EvalCaseResult:
    evaluators = build_evaluators(case, judge_model)
    try:
        with capture_spans(settings).case(case.name):
            run = await run_traced(spec, case.input, settings, tools)
        native = Case(
            name=case.name,
            input=_query(case),
            expected_output=case.expected_output,
            expected_trajectory=list(case.expected_tools) or None,
        )
        report = await Experiment(cases=[native], evaluators=evaluators).run_evaluations_async(
            lambda _case: {"output": run.output, "trajectory": run.tool_calls}
        )
    except ConfigError:
        raise
    except Exception as error:  # one failed case must not stop the evaluation
        logger.warning("case %s failed: %s", case.name, type(error).__name__)
        reason = f"the run failed ({type(error).__name__}): {error}"
        return failed_result(case, repetition, redact(reason, secret_values(settings)))
    return to_case_result(case, repetition, report, run, settings.eval_pass_threshold)


def _judge_name(settings: Settings, needs_judge: bool) -> str:
    if not needs_judge:
        return ""
    provider = settings.eval_judge_provider.value if settings.eval_judge_provider else ""
    return f"{provider}:{settings.eval_judge_model_id}"


async def evaluate(
    spec: ProjectSpec, cases: list[EvalCase], settings: Settings | None = None
) -> EvalReport:
    """Run every case `EVAL_REPETITIONS` times and score it. Returns the neutral report."""
    settings = settings or load_settings()
    capture_spans(settings)  # installed once, before any agent exists
    needs_judge = any(EvalKind.output_rubric in c.kinds for c in cases)
    judge_model: Model | None = None
    if needs_judge:
        if not (settings.eval_judge_provider and settings.eval_judge_model_id):
            raise ConfigError(
                "Set EVAL_JUDGE_PROVIDER and EVAL_JUDGE_MODEL_ID in .env to judge rubrics."
            )
        require_credentials(settings, [settings.eval_judge_provider])
        judge_model = providers.make_model(
            settings, settings.eval_judge_provider, settings.eval_judge_model_id
        )
    tools = resolve_tools(spec)
    started = datetime.now(UTC).isoformat()
    results = [
        await _evaluate_once(spec, case, repetition, settings, judge_model, tools)
        for case in cases
        for repetition in range(1, settings.eval_repetitions + 1)
    ]
    rate = sum(r.passed for r in results) / len(results) if results else 0.0
    return EvalReport(
        framework=FRAMEWORK,
        framework_version=importlib.metadata.version(FRAMEWORK_PACKAGE),
        judge_model=_judge_name(settings, needs_judge),
        started_at=started,
        cases=results,
        summary=EvalSummary(
            pass_rate=rate,
            threshold=settings.eval_pass_threshold,
            passed=rate >= settings.eval_pass_threshold,
        ),
    )


def write_eval_report(report: EvalReport, path: Path) -> Path:
    """Write the evaluation results JSON (validated by its model)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return path
