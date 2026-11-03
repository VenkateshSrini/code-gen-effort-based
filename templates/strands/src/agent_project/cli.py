"""Command line logic for run.py and eval.py. Returns text; the scripts print it."""

import argparse
import asyncio
import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from agent_project.agents import run_traced
from agent_project.errors import (
    ConfigError,
    RequestLimitError,
    UnsupportedProviderError,
)
from agent_project.evaluation import FRAMEWORK, evaluate, write_eval_report
from agent_project.redaction import redact
from agent_project.settings import (
    Settings,
    load_settings,
    require_credentials,
    secret_values,
)
from agent_project.spec_model import ProjectSpec, load_spec
from agent_project.telemetry import capture_spans, dump_spans
from agent_project.tool_loader import resolve_tools, stub_tool_names

JSON_SUFFIX = ".json"
USAGE_ERRORS = (ConfigError, UnsupportedProviderError, RequestLimitError)


@dataclass
class CliResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""


def _load(spec_arg: str | None) -> tuple[Settings, ProjectSpec]:
    """Settings, spec and credentials of every provider the spec uses (or one clear error)."""
    settings = load_settings()
    path = Path(spec_arg) if spec_arg else settings.spec_path
    if path is None:
        raise ConfigError("Give the spec with --spec or set SPEC_PATH in .env.")
    spec = load_spec(path)
    require_credentials(settings, {a.model.provider for a in spec.agents})
    return settings, spec


def _read_input(args: argparse.Namespace) -> str | Mapping[str, str]:
    if args.input is not None:
        return str(args.input)
    if args.input_file is None:
        raise ConfigError("Give the input with --input or --input-file.")
    path = Path(args.input_file)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{path}: cannot read the input file ({error}).") from None
    if path.suffix.lower() != JSON_SUFFIX:
        return text
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: a .json input must be a mapping of input names to texts.")
    return {str(k): str(v) for k, v in data.items()}


def _guarded(action: Callable[[Sequence[str]], CliResult], argv: Sequence[str]) -> CliResult:
    """Turn errors into one short message (secrets redacted), never a stack trace."""
    try:
        return action(argv)
    except USAGE_ERRORS as error:
        return CliResult(2, stderr=f"Error: {error}\n")
    except Exception as error:  # last resort: one short redacted line
        try:
            secrets = secret_values(load_settings())
        except ConfigError:
            secrets = []
        message = redact(f"{type(error).__name__}: {error}", secrets)
        return CliResult(1, stderr=f"Run failed ({message}).\n")


def _warn_stubs(spec: ProjectSpec) -> str:
    stubs = stub_tool_names(resolve_tools(spec))
    return f"Warning: unimplemented tools (stubs): {', '.join(stubs)}\n" if stubs else ""


def _run(argv: Sequence[str]) -> CliResult:
    parser = argparse.ArgumentParser(prog="run.py", description="Run the agents of a spec.")
    parser.add_argument("--spec")
    parser.add_argument("--input")
    parser.add_argument("--input-file")
    parser.add_argument("--otel-out")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)
    settings, spec = _load(args.spec)
    warning = _warn_stubs(spec)
    if args.validate_only:
        names = ", ".join(a.name for a in spec.agents)
        return CliResult(0, f"spec ok: {len(spec.agents)} agents ({names})\n", warning)
    user_input = _read_input(args)
    capture = capture_spans(settings) if args.otel_out else None
    if capture is None:
        run = asyncio.run(run_traced(spec, user_input, settings))
    else:
        with capture.case(spec.project_name):
            run = asyncio.run(run_traced(spec, user_input, settings))
        dump_spans(capture, Path(args.otel_out), FRAMEWORK, uuid.uuid4().hex)
    return CliResult(0, run.output + "\n", warning)


def _eval(argv: Sequence[str]) -> CliResult:
    parser = argparse.ArgumentParser(prog="eval.py", description="Evaluate the agents of a spec.")
    parser.add_argument("--spec")
    args = parser.parse_args(argv)
    settings, spec = _load(args.spec)
    report = asyncio.run(evaluate(spec, spec.eval_cases, settings))
    run_id = uuid.uuid4().hex
    folder = Path.cwd() / settings.runs_dirname / run_id
    results = write_eval_report(report, folder / settings.eval_results_filename)
    traces = dump_spans(
        capture_spans(settings),
        folder / settings.otel_traces_filename,
        FRAMEWORK,
        run_id,
    )
    summary = report.summary
    text = (
        f"run_id={run_id}\nevaluation={results}\notel={traces}\n"
        f"pass_rate={summary.pass_rate:.3f} threshold={summary.threshold:.3f} "
        f"passed={summary.passed}\n"
    )
    return CliResult(0 if summary.passed else 1, text, _warn_stubs(spec))


def run_cli(argv: Sequence[str]) -> CliResult:
    return _guarded(_run, argv)


def eval_cli(argv: Sequence[str]) -> CliResult:
    return _guarded(_eval, argv)
