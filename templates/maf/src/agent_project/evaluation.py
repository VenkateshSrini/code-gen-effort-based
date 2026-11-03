"""Evaluation with the MAF local evaluators and an explicit judge model.

Scores of MAF's local evaluator are pass/fail (1.0 or 0.0). The judge's own 0..1 score is
kept in `Verdict` and reported as the score of the rubric check.
"""

import importlib.metadata
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_framework import (
    Agent,
    CheckResult,
    EvalItem,
    EvalItemResult,
    LocalEvaluator,
    Message,
    evaluator,
    tool_called_check,
)
from pydantic import BaseModel, Field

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

FRAMEWORK = Framework.maf
FRAMEWORK_PACKAGE = "agent-framework-core"
RUBRIC_CHECK = "output_rubric"


class JudgeVerdict(BaseModel):
    score: float = Field(ge=0, le=1, description="0 (fails the rubric) to 1 (fully meets it)")
    reason: str = Field(description="One short sentence explaining the score")


@dataclass
class Verdict:
    """The judge's raw answer for one run (the evaluator itself only keeps pass/fail)."""

    score: float | None = None


def _rubric_check(judge: Agent, threshold: float, verdict: Verdict) -> Any:  # EvalCheck
    @evaluator(name=RUBRIC_CHECK)
    async def check(query: str, response: str, expected_output: str | None) -> CheckResult:
        parts = [f"Input: {query}", f"Output: {response}"]
        if expected_output:
            parts.append(f"Expected output: {expected_output}")
        reply = await judge.run("\n\n".join(parts), options={"response_format": JudgeVerdict})
        result = reply.value
        if not isinstance(result, JudgeVerdict):
            return CheckResult(False, "the judge did not return a valid verdict", RUBRIC_CHECK)
        verdict.score = result.score
        return CheckResult(
            result.score >= threshold, f"score={result.score:.3f}: {result.reason}", RUBRIC_CHECK
        )

    return check


def build_checks(
    case: EvalCase,
    judge_client: Any,
    threshold: float,
    verdict: Verdict,  # chat client
) -> list[Any]:
    checks: list[Any] = []
    if EvalKind.output_rubric in case.kinds:
        if not case.rubric:
            raise ConfigError(f"Eval case '{case.name}' uses output_rubric but has no rubric.")
        judge = Agent(judge_client, case.rubric, name="judge")
        checks.append(_rubric_check(judge, threshold, verdict))
    if EvalKind.tool_trajectory in case.kinds:
        if not case.expected_tools:
            raise ConfigError(f"Eval case '{case.name}' uses tool_trajectory but lists no tools.")
        checks.append(tool_called_check(*case.expected_tools))
    return checks


def tools_used(messages: list[Message]) -> list[str]:
    return [
        c.name for m in messages for c in (m.contents or []) if c.type == "function_call" and c.name
    ]


def to_case_result(
    case: EvalCase, repetition: int, result: EvalItemResult, run: TopologyRun, verdict: Verdict
) -> EvalCaseResult:
    """The ONE place native results become our neutral result format."""
    scores = {s.name: float(s.score) for s in result.scores}
    if verdict.score is not None:
        scores[RUBRIC_CHECK] = verdict.score
    reasons = [str(s.sample.get("reason", "")) for s in result.scores if s.sample]
    return EvalCaseResult(
        name=case.name,
        repetition=repetition,
        scores=scores,
        passed=bool(result.is_passed),
        reasons=reasons,
        tools_used=tools_used(run.messages),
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
    judge_client: Any,  # chat client
    tools: Mapping[str, Tool],
) -> EvalCaseResult:
    verdict = Verdict()
    checks = build_checks(case, judge_client, settings.eval_pass_threshold, verdict)
    try:
        with capture_spans(settings).case(case.name):
            run = await run_traced(spec, case.input, settings, tools)
            conversation = [Message(role="user", contents=[_query(case)]), *run.messages]
            item = EvalItem(conversation=conversation, expected_output=case.expected_output)
            results = await LocalEvaluator(*checks).evaluate([item], eval_name=case.name)
    except ConfigError:
        raise
    except Exception as error:  # one failed case must not stop the evaluation
        logger.warning("case %s failed: %s", case.name, type(error).__name__)
        reason = f"the run failed ({type(error).__name__}): {error}"
        return failed_result(case, repetition, redact(reason, secret_values(settings)))
    return to_case_result(case, repetition, results.items[0], run, verdict)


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
    capture_spans(settings)  # installed once, before any agent (including the judge) exists
    needs_judge = any(EvalKind.output_rubric in c.kinds for c in cases)
    judge_client: Any = None
    if needs_judge:
        if not (settings.eval_judge_provider and settings.eval_judge_model_id):
            raise ConfigError(
                "Set EVAL_JUDGE_PROVIDER and EVAL_JUDGE_MODEL_ID in .env to judge rubrics."
            )
        require_credentials(settings, [settings.eval_judge_provider])
        judge_client = providers.make_model(
            settings, settings.eval_judge_provider, settings.eval_judge_model_id
        )
    tools = resolve_tools(spec)
    started = datetime.now(UTC).isoformat()
    results = [
        await _evaluate_once(spec, case, repetition, settings, judge_client, tools)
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
