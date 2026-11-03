"""Run or evaluate a generated project in a subprocess (paid actions; the caller confirms)."""

import json
import logging
import uuid
from collections.abc import Mapping
from pathlib import Path

from adaptive_planner.commands import Runner, run_isolated, tail
from adaptive_planner.contract import RUN_INPUT_FILENAME, RUN_OUTPUT_FILENAME
from adaptive_planner.errors import ConfigError, ProviderError
from adaptive_planner.generator import UV, existing_project
from adaptive_planner.project_env import project_environment
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.redaction import redact, secret_values
from adaptive_planner.results import EvalRunResult, RunResult
from adaptive_planner.schemas import ModelRef, Plan, ProjectSpec, Provider
from adaptive_planner.services.plans import eval_context
from adaptive_planner.services.state import load_plan
from adaptive_planner.settings import Settings
from adaptive_planner.spec import load_spec

logger = logging.getLogger(__name__)

USAGE_EXIT_CODE = 2  # the project's own "bad configuration or input" code


def _project(settings: Settings, plan: Plan) -> tuple[Path, Path, ProjectSpec]:
    """Project folder, spec file and spec of an already generated project."""
    folder, spec_file = existing_project(settings, plan.project_name)
    return folder, spec_file, load_spec(spec_file)


def _providers(spec: ProjectSpec, judge: ModelRef | None = None) -> list[Provider]:
    used = [a.model.provider for a in spec.agents] + ([judge.provider] if judge else [])
    return list(dict.fromkeys(used))


def _input_args(spec: ProjectSpec, user_input: str, folder: Path) -> list[str]:
    """Plain text for a one-input entry agent; a JSON mapping (as a file) for several."""
    entry = next(a for a in spec.agents if a.name == spec.entry_agent)
    if len(entry.inputs) == 1:
        return ["--input", user_input]
    try:
        mapping = json.loads(user_input)
    except json.JSONDecodeError:
        mapping = None
    if not isinstance(mapping, dict):
        raise ConfigError(
            f"The entry agent '{entry.name}' takes the inputs {entry.inputs}: give them as a "
            "JSON object, for example "
            + json.dumps(dict.fromkeys(entry.inputs, "..."))
            + "."
        )
    path = folder / RUN_INPUT_FILENAME
    path.write_text(json.dumps(mapping), encoding="utf-8")
    return ["--input-file", str(path)]


def _fail(
    settings: Settings, env: Mapping[str, str], exit_code: int, stderr: str
) -> Exception:
    """A short, redacted message for a failed subprocess; the detail goes to the log."""
    message = redact(tail(stderr, 3), secret_values(settings, env))
    logger.warning("generated project failed (exit %s): %s", exit_code, message)
    if exit_code == USAGE_EXIT_CODE:
        return ConfigError(
            message or "The project rejected its configuration or input."
        )
    return ProviderError(f"The run failed: {message or 'no details'}")


async def run_project(
    settings: Settings,
    plan_id: str,
    user_input: str,
    run: Runner = run_isolated,
) -> RunResult:
    """One real run of the generated project. Saved under runs/<run id>/."""
    plan = load_plan(settings, plan_id).plan
    folder, spec_file, spec = _project(settings, plan)
    run_id = uuid.uuid4().hex
    out_dir = folder / settings.runs_dirname / run_id
    out_dir.mkdir(parents=True)
    otel_file = out_dir / settings.otel_traces_filename
    args = [UV, "run", "--locked", "python", "run.py", "--spec", str(spec_file)]
    args += _input_args(spec, user_input, out_dir) + ["--otel-out", str(otel_file)]
    env = project_environment(settings, _providers(spec))
    done = run(args, folder, env, settings.command_timeout_seconds)
    if not done.ok:
        raise _fail(settings, env, done.returncode, done.stderr)
    output = done.stdout.rstrip("\n")
    output_file = out_dir / RUN_OUTPUT_FILENAME
    output_file.write_text(output, encoding="utf-8")
    return RunResult(
        run_id=run_id,
        output=output,
        output_file=str(output_file),
        otel_file=str(otel_file) if otel_file.exists() else None,
        exit_code=done.returncode,
    )


PATH_KEYS = (
    "run_id",
    "evaluation",
    "otel",
)  # one per line; the value may contain spaces


def _parse_summary(stdout: str) -> dict[str, str]:
    """The key=value output of eval.py: path lines, and one line of space-separated pairs."""
    summary: dict[str, str] = {}
    for line in stdout.splitlines():
        key, _, rest = line.partition("=")
        if key in PATH_KEYS:
            summary[key] = rest
            continue
        for token in line.split():
            name, _, value = token.partition("=")
            summary[name] = value
    return summary


async def run_evaluation(
    settings: Settings,
    plan_id: str,
    adapters: dict[Provider, Adapter] = ADAPTERS,
    run: Runner = run_isolated,
) -> EvalRunResult:
    """Evaluate the generated project (costs money). A low pass rate is a result, not an error."""
    plan = load_plan(settings, plan_id).plan
    folder, spec_file, spec = _project(settings, plan)
    _, judge = await eval_context(settings, plan, adapters)
    env = project_environment(settings, _providers(spec, judge), judge)
    args = [UV, "run", "--locked", "python", "eval.py", "--spec", str(spec_file)]
    done = run(args, folder, env, settings.command_timeout_seconds)
    summary = _parse_summary(done.stdout)
    if done.returncode not in (0, 1) or "evaluation" not in summary:
        raise _fail(settings, env, done.returncode, done.stderr or done.stdout)
    return EvalRunResult(
        run_id=summary["run_id"],
        evaluation_file=summary["evaluation"],
        otel_file=summary["otel"],
        pass_rate=float(summary["pass_rate"]),
        threshold=float(summary["threshold"]),
        passed=summary["passed"] == "True",
    )


def read_spec_text(settings: Settings, plan_id: str) -> str:
    """The spec file of a generated project (what `GET /plans/{id}/spec` returns)."""
    _, spec_file = existing_project(
        settings, load_plan(settings, plan_id).plan.project_name
    )
    return spec_file.read_text(encoding="utf-8")


def read_run_file(settings: Settings, plan_id: str, run_id: str, kind: str) -> str:
    """The evaluation results or the OTEL traces of a run ('evaluation' or 'otel')."""
    if not run_id.isalnum():
        raise ConfigError(f"'{run_id}' is not a run id.")
    folder, _ = existing_project(
        settings, load_plan(settings, plan_id).plan.project_name
    )
    names = {
        "evaluation": settings.eval_results_filename,
        "otel": settings.otel_traces_filename,
    }
    if kind not in names:
        raise ConfigError(f"Unknown run file '{kind}'.")
    path = folder / settings.runs_dirname / run_id / names[kind]
    if not path.exists():
        raise ConfigError(f"{path} does not exist.")
    return path.read_text(encoding="utf-8")
