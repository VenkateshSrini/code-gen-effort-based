"""Generate a project: copy the verified template, write the spec, render tool stubs.

No LLM is involved and no template file is ever modified: the output differs from the
template only by the spec file and the tool stubs.
"""

import shutil
from collections.abc import Mapping
from pathlib import Path

from adaptive_planner.commands import Runner, tail
from adaptive_planner.contract import IGNORED_DIRS
from adaptive_planner.errors import ConfigError
from adaptive_planner.naming import sanitize
from adaptive_planner.results import GenerationCheck, GenerationResult
from adaptive_planner.schemas import ProjectSpec
from adaptive_planner.settings import Settings
from adaptive_planner.spec import dump_spec
from adaptive_planner.tool_stub import render_tool_stub

TOOLS_DIRNAME = "tools"
UV = "uv"


def project_dir(settings: Settings, spec: ProjectSpec) -> Path:
    return settings.output_dir / sanitize(spec.project_name)


def existing_project(settings: Settings, project_name: str) -> tuple[Path, Path]:
    """(folder, spec file) of an already generated project, or a clear error."""
    folder = (settings.output_dir / sanitize(project_name)).resolve()
    spec_file = folder / settings.spec_filename
    if not spec_file.exists():
        raise ConfigError(f"{spec_file} does not exist. Generate the project first.")
    return folder, spec_file


def copy_template(template_dir: Path, destination: Path) -> None:
    """Copy the template tree byte for byte (caches and virtual environments excluded)."""
    if destination.exists():
        raise ConfigError(
            f"{destination} already exists. Remove or rename it, or change the project name; "
            "existing files are never overwritten."
        )
    ignore = shutil.ignore_patterns(*IGNORED_DIRS, "*.pyc")
    shutil.copytree(template_dir, destination, ignore=ignore)


def write_stubs(spec: ProjectSpec, destination: Path) -> list[str]:
    """One typed stub module per tool without an implementation. Returns the tool names."""
    stubbed = []
    for tool in spec.tools:
        if tool.implementation is None:
            path = destination / TOOLS_DIRNAME / f"{tool.name}.py"
            path.write_text(render_tool_stub(tool), encoding="utf-8")
            stubbed.append(tool.name)
    return stubbed


def commands_for(settings: Settings, destination: Path) -> list[str]:
    """The exact commands a user runs next, as text."""
    spec = settings.spec_filename
    return [
        f"cd {destination}",
        f"{UV} sync --locked",
        f"{UV} run python run.py --spec {spec} --validate-only",
        f'{UV} run python run.py --spec {spec} --input "<your text>"',
        f"{UV} run python eval.py --spec {spec}",
    ]


def _check(
    name: str,
    run: Runner,
    args: list[str],
    cwd: Path,
    env: Mapping[str, str],
    timeout: float,
) -> GenerationCheck:
    result = run([UV, *args], cwd, env, timeout)
    detail = "ok" if result.ok else tail(result.stderr or result.stdout)
    return GenerationCheck(name=name, passed=result.ok, detail=detail)


def run_checks(
    settings: Settings, destination: Path, env: Mapping[str, str], run: Runner
) -> list[GenerationCheck]:
    """Cheap offline checks. Each is reported honestly; none is assumed to pass."""
    timeout = settings.command_timeout_seconds
    spec_file = destination / settings.spec_filename
    compile_args = ["run", "--locked", "python", "-m", "compileall", "-q"]
    compile_args += ["src", TOOLS_DIRNAME, "run.py", "eval.py"]
    validate_args = [
        "run",
        "--locked",
        "python",
        "run.py",
        "--spec",
        str(spec_file),
        "--validate-only",
    ]
    return [
        _check("code compiles", run, compile_args, destination, env, timeout),
        _check(
            "spec loads, credentials set, tools resolve",
            run,
            validate_args,
            destination,
            env,
            timeout,
        ),
    ]


def generate_files(
    settings: Settings,
    spec: ProjectSpec,
    template_dir: Path,
    env: Mapping[str, str],
    run: Runner,
) -> GenerationResult:
    """Copy, write the spec, write the stubs, then check. Creates exactly one new folder."""
    destination = project_dir(settings, spec).resolve()
    copy_template(template_dir, destination)
    spec_file = destination / settings.spec_filename
    dump_spec(spec, spec_file, settings.spec_format)
    stubbed = write_stubs(spec, destination)
    return GenerationResult(
        project_dir=str(destination),
        spec_file=str(spec_file),
        framework=spec.framework,
        stubbed_tools=stubbed,
        checks=run_checks(settings, destination, env, run),
        commands=commands_for(settings, destination),
    )
