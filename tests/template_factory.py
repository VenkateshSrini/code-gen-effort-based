"""A tiny synthetic template and a scripted command runner for verify-template tests."""

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from adaptive_planner.commands import CommandResult, run_command
from adaptive_planner.contract import (
    MODULES,
    RUNTIME_VARIABLES,
    credential_variables,
)
from adaptive_planner.manifest import TemplateManifest, write_manifest
from adaptive_planner.results import SPEC_SCHEMA_FILENAME
from adaptive_planner.schemas import Framework, Provider
from adaptive_planner.settings import Settings
from tests.conftest import CONFIG, ROOT, make_settings

PACKAGE = "demo_pkg"
FRAMEWORK = Framework.maf
OK = CommandResult(0, "", "")


def env_fields() -> list[str]:
    credentials = [v for names in credential_variables().values() for v in names]
    return sorted({*RUNTIME_VARIABLES, *credentials})


def module_source(name: str) -> str:
    return f'"""Module {name}."""\n\n\ndef function_{name}() -> str:\n    return "{name} result"\n'


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_template(root: Path) -> Path:
    """A template that passes every static check."""
    template = root / FRAMEWORK.value
    write(template / "README.md", "Run it with uv.\n")
    write(
        template / "pyproject.toml",
        '[project]\nname = "demo"\nversion = "0.1.0"\nrequires-python = ">=3.12"\n'
        'dependencies = ["pydantic>=2", "pydantic-settings", "agent-framework-core"]\n\n'
        '[dependency-groups]\ndev = ["pytest", "ruff", "mypy"]\n',
    )
    write(template / "uv.lock", "# lock\n")
    write(template / ".python-version", "3.12\n")
    ignored = (CONFIG / "policy.yaml").read_text()
    entries = [
        ".env",
        ".venv/",
        "runs/",
        "__pycache__/",
        ".mypy_cache/",
        ".ruff_cache/",
        ".pytest_cache/",
    ]
    assert all(
        e in ignored for e in entries
    )  # keep the factory in step with the policy
    write(template / ".gitignore", "\n".join(entries) + "\n")
    write(template / ".env.example", "".join(f"# {f}\n{f}=\n" for f in env_fields()))
    write(template / "src" / PACKAGE / "__init__.py", "")
    for module in MODULES:
        write(template / "src" / PACKAGE / f"{module}.py", module_source(module))
    write(template / "tools" / "__init__.py", "")
    write(template / "run.py", module_source("run_script"))
    write(template / "eval.py", module_source("eval_script"))
    write(
        template / "tests" / "test_demo.py",
        "def test_demo() -> None:\n    assert True\n",
    )
    return template


def make_settings_for(root: Path) -> Settings:
    """Settings whose templates_dir and contract_tests_dir live under `root`."""
    contract = root / "contract_tests"
    shutil.copytree(ROOT / "contract_tests" / "specs", contract / "specs")
    shutil.copy(
        ROOT / "contract_tests" / SPEC_SCHEMA_FILENAME, contract / SPEC_SCHEMA_FILENAME
    )
    (contract / FRAMEWORK.value).mkdir()
    return make_settings(
        root, templates_dir=root / "templates", contract_tests_dir=contract
    )


class ScriptedRunner:
    """Answers uv commands with canned results; real commands (pylint) really run."""

    def __init__(self, settings: Settings, fields: list[str] | None = None) -> None:
        self.fields = env_fields() if fields is None else fields
        self.schema = (settings.contract_tests_dir / SPEC_SCHEMA_FILENAME).read_text()
        self.imports_failures: list[str] = []
        self.supported = ["openai", "anthropic"]
        self.fail_when: dict[
            str, CommandResult
        ] = {}  # substring of the command -> result
        self.calls: list[str] = []
        self.real_pylint = False  # pylint is slow: only the duplicate-code test runs it
        self.envs: list[dict[str, str]] = []

    def __call__(
        self,
        args: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None,
        timeout: float,
    ) -> CommandResult:
        line = " ".join(args)
        self.calls.append(line)
        self.envs.append(dict(env or {}))
        for needle, result in self.fail_when.items():
            if needle in line:
                return result
        if "pylint" in line:
            return run_command(args, cwd, env, timeout) if self.real_pylint else OK
        if "importlib.import_module" in line:
            return CommandResult(0, json.dumps(self.imports_failures), "")
        if "Settings.model_fields" in line:
            return CommandResult(0, json.dumps(self.fields), "")
        if "model_json_schema" in line:
            return CommandResult(0, json.dumps(json.loads(self.schema)), "")
        if "supported_providers" in line:
            return CommandResult(0, json.dumps(self.supported), "")
        return OK


def write_manifest_for(
    template: Path, providers: list[Provider] | None = None, spec_version: int = 1
) -> None:
    """A manifest as `verify-template --write-manifest` would write it (for generator tests)."""
    manifest = TemplateManifest(
        framework=FRAMEWORK,
        spec_version=spec_version,
        supported_providers=providers or [Provider.openai, Provider.anthropic],
        verified_at="2026-11-03T00:00:00+00:00",
    )
    write_manifest(template, manifest)
