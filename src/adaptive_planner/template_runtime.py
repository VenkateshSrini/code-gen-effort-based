"""`verify-template` checks that run commands inside the template's own uv environment."""

import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from adaptive_planner.codechecks import imported_names
from adaptive_planner.commands import Runner, tail
from adaptive_planner.contract import (
    ENV_SPECS_DIR,
    ENV_TEMPLATE_DIR,
    RUNTIME_VARIABLES,
    credential_variables,
)
from adaptive_planner.results import SPEC_SCHEMA_FILENAME
from adaptive_planner.schemas import Provider
from adaptive_planner.template_static import (
    CheckEnv,
    env_example_entries,
    template_files,
)

ENV_IMPORTS = "TEMPLATE_CHECK_IMPORTS"  # JSON handed to the import-resolution script
UV = "uv"

# Runs inside the template environment: every import must resolve.
IMPORT_SCRIPT = """
import importlib, json, os
failures = []
for module, names in json.loads(os.environ["TEMPLATE_CHECK_IMPORTS"]):
    try:
        loaded = importlib.import_module(module)
    except Exception as error:
        failures.append(f"module '{module}' cannot be imported ({type(error).__name__})")
        continue
    for name in names:
        if name != "*" and not hasattr(loaded, name):
            try:
                importlib.import_module(f"{module}.{name}")
            except Exception:
                failures.append(f"'{module}' has no name '{name}'")
print(json.dumps(failures))
"""

RuntimeCheck = Callable[[CheckEnv, Runner], list[str]]


def _source_env(env: CheckEnv) -> dict[str, str]:
    paths = [env.template_dir / "src", env.template_dir]
    return {"PYTHONPATH": os.pathsep.join(str(p) for p in paths)}


def _uv(
    env: CheckEnv,
    run: Runner,
    label: str,
    args: Sequence[str],
    extra: Mapping[str, str] | None = None,
) -> list[str]:
    result = run([UV, *args], env.template_dir, extra, env.timeout)
    if result.ok:
        return []
    return [
        f"[{label}] `uv {' '.join(args)}` failed:\n{tail(result.stderr or result.stdout)}"
    ]


def check_lock_and_sync(env: CheckEnv, run: Runner) -> list[str]:
    return _uv(env, run, "lock", ["lock", "--check"]) + _uv(
        env, run, "sync", ["sync", "--locked"]
    )


def check_static(env: CheckEnv, run: Runner) -> list[str]:
    targets = ["src", "tests", "tools", "run.py", "eval.py"]
    return (
        _uv(
            env,
            run,
            "compile",
            ["run", "--locked", "python", "-m", "compileall", "-q", *targets],
        )
        + _uv(env, run, "ruff", ["run", "--locked", "ruff", "check", "."])
        + _uv(env, run, "mypy", ["run", "--locked", "mypy", "--strict", *targets])
    )


def _python(
    env: CheckEnv, run: Runner, args: Sequence[str], extra: Mapping[str, str]
) -> tuple[list[str], str]:
    """Run python in the template environment. Returns (failures, stdout)."""
    result = run(
        [UV, "run", "--locked", "python", *args],
        env.template_dir,
        {**_source_env(env), **extra},
        env.timeout,
    )
    if result.ok:
        return [], result.stdout
    return [
        f"[run] python {' '.join(args[:2])} failed:\n{tail(result.stderr or result.stdout)}"
    ], ""


def check_imports(env: CheckEnv, run: Runner) -> list[str]:
    """Every absolute import (module and imported names) resolves in the template env."""
    wanted: dict[str, set[str]] = {}
    for path in template_files(env):
        if path.suffix == ".py":
            for module, names in imported_names(path):
                wanted.setdefault(module, set()).update(names)
    payload = json.dumps([[m, sorted(n)] for m, n in sorted(wanted.items())])
    problems, out = _python(env, run, ["-c", IMPORT_SCRIPT], {ENV_IMPORTS: payload})
    if problems:
        return [p.replace("[run]", "[imports]") for p in problems]
    return [f"[imports] {line}" for line in json.loads(out)]


def _settings_fields(env: CheckEnv, run: Runner) -> tuple[list[str], set[str]]:
    code = f"import json; from {env.package}.settings import Settings; print(json.dumps(sorted(Settings.model_fields)))"
    problems, out = _python(env, run, ["-c", code], {})
    return [p.replace("[run]", "[hygiene]") for p in problems], {
        f.upper() for f in json.loads(out or "[]")
    }


def check_env_example(env: CheckEnv, run: Runner) -> list[str]:
    """.env.example keys equal the Settings fields and cover the contract variables."""
    problems, fields = _settings_fields(env, run)
    if problems:
        return problems
    keys = set(env_example_entries(env))
    required = set(RUNTIME_VARIABLES) | {
        v for names in credential_variables().values() for v in names
    }
    out = [
        f"[hygiene] .env.example has '{k}', which is not a Settings field"
        for k in sorted(keys - fields)
    ]
    out += [
        f"[hygiene] Settings field '{f}' is missing from .env.example"
        for f in sorted(fields - keys)
    ]
    out += [
        f"[hygiene] Settings lacks the contract variable '{v}'"
        for v in sorted(required - fields)
    ]
    return out


def check_spec_schema(env: CheckEnv, run: Runner) -> list[str]:
    """The template's ProjectSpec has exactly the JSON Schema of the host's spec file."""
    code = f"import json; from {env.package}.spec_model import ProjectSpec; print(json.dumps(ProjectSpec.model_json_schema()))"
    problems, out = _python(env, run, ["-c", code], {})
    if problems:
        return [p.replace("[run]", "[spec-schema]") for p in problems]
    expected = json.loads(
        (env.contract_root / SPEC_SCHEMA_FILENAME).read_text(encoding="utf-8")
    )
    if json.loads(out) != expected:
        return [
            f"[spec-schema] the template's ProjectSpec differs from {SPEC_SCHEMA_FILENAME}"
        ]
    return []


def read_supported_providers(
    env: CheckEnv, run: Runner
) -> tuple[list[str], list[Provider]]:
    code = f"import json; from {env.package}.providers import supported_providers; print(json.dumps(sorted(p.value for p in supported_providers())))"
    problems, out = _python(env, run, ["-c", code], {})
    if problems:
        return [p.replace("[run]", "[providers]") for p in problems], []
    return [], [Provider(v) for v in json.loads(out)]


def check_duplicates(env: CheckEnv, run: Runner) -> list[str]:
    """Duplicate-code detector (pylint's duplicate-code check) over the template code."""
    targets = [f"src/{env.package}", "tools", "run.py", "eval.py"]
    args = [
        sys.executable,
        "-m",
        "pylint",
        "--disable=all",
        "--enable=duplicate-code",
        f"--min-similarity-lines={env.duplicate_min_lines}",
        *targets,
    ]
    result = run(args, env.template_dir, None, env.timeout)
    if result.ok:
        return []
    return [f"[dry] duplicated code found:\n{tail(result.stdout or result.stderr, 30)}"]


def check_contract_tests(env: CheckEnv, run: Runner) -> list[str]:
    if not env.framework_tests_dir.exists():
        return [f"[contract-tests] {env.framework_tests_dir} does not exist"]
    extra = {ENV_TEMPLATE_DIR: str(env.template_dir), ENV_SPECS_DIR: str(env.specs_dir)}
    return _uv(
        env,
        run,
        "contract-tests",
        [
            "run",
            "--locked",
            "python",
            "-m",
            "pytest",
            str(env.framework_tests_dir),
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        extra,
    )


def check_own_tests(env: CheckEnv, run: Runner) -> list[str]:
    return _uv(
        env,
        run,
        "own-tests",
        [
            "run",
            "--locked",
            "python",
            "-m",
            "pytest",
            "tests",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
    )


RUNTIME_CHECKS: tuple[RuntimeCheck, ...] = (
    check_lock_and_sync,
    check_static,
    check_imports,
    check_env_example,
    check_spec_schema,
    check_duplicates,
    check_contract_tests,
    check_own_tests,
)
