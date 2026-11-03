import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from adaptive_planner.codechecks import imported_names, size_violations, string_literals
from adaptive_planner.commands import CommandResult
from adaptive_planner.errors import ConfigError
from adaptive_planner.manifest import manifest_path, read_manifest
from adaptive_planner.results import TemplateReport
from adaptive_planner.schemas import Framework, Provider
from adaptive_planner.settings import Settings
from adaptive_planner.template_check import main, verify_template
from tests.template_factory import (
    FRAMEWORK,
    PACKAGE,
    ScriptedRunner,
    make_settings_for,
    make_template,
    write,
)

CLOCK_TIME = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)


class Setup:
    def __init__(self, root: Path) -> None:
        self.settings: Settings = make_settings_for(root)
        self.template = make_template(self.settings.templates_dir)
        self.runner = ScriptedRunner(self.settings)

    def verify(self, write_manifest: bool = False) -> TemplateReport:
        return verify_template(
            self.settings, FRAMEWORK, write_manifest, self.runner, lambda: CLOCK_TIME
        )

    def failures(self) -> str:
        return "\n".join(self.verify().failures)


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def code(setup: Setup, name: str) -> Path:
    return setup.template / "src" / PACKAGE / f"{name}.py"


# ---- the passing path ----


def test_good_template_passes_and_manifest_is_opt_in(setup: Setup) -> None:
    report = setup.verify()
    assert report.failures == [] and report.passed and not report.manifest_written
    assert not manifest_path(setup.template).exists()
    assert report.supported_providers == [Provider.openai, Provider.anthropic]


def test_manifest_written_only_on_full_pass(setup: Setup) -> None:
    report = setup.verify(write_manifest=True)
    assert report.manifest_written
    manifest = read_manifest(setup.template)
    assert (
        manifest.framework is FRAMEWORK
        and manifest.verified_at == CLOCK_TIME.isoformat()
    )
    assert manifest.supported_providers == [Provider.openai, Provider.anthropic]


def test_failing_template_gets_no_manifest(setup: Setup) -> None:
    write(setup.template / "plan.json", "{}")
    report = setup.verify(write_manifest=True)
    assert not report.passed and not report.manifest_written
    assert not manifest_path(setup.template).exists()


# ---- one test per rejection ----


def test_rejects_disallowed_paths_and_reports_missing_files(setup: Setup) -> None:
    write(setup.template / "plan.json", "{}")
    write(setup.template / "tools" / "search.py", "x = 1\n")
    (setup.template / "run.py").unlink()
    text = setup.failures()
    assert "not allowed by the contract: plan.json" in text
    assert "not allowed by the contract: tools/search.py" in text
    assert "required file is missing: run.py" in text


def test_rejects_disallowed_dependencies(setup: Setup) -> None:
    pyproject = setup.template / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text()
        .replace('"agent-framework-core"', '"agent-framework-core", "requests>=2"')
        .replace('"mypy"', '"mypy", "black"')
    )
    text = setup.failures()
    assert "'requests>=2' is not in the policy allow-lists" in text
    assert "dev dependency 'black' is not allowed" in text


def test_rejects_other_package_managers(setup: Setup) -> None:
    write(setup.template / "README.md", "Install with pip install x.\n")
    assert "README.md:1 mentions another package manager" in setup.failures()


def test_rejects_hallucinated_import(setup: Setup) -> None:
    setup.runner.imports_failures = ["'demo_pkg.agents' has no name 'made_up'"]
    assert "[imports] 'demo_pkg.agents' has no name 'made_up'" in setup.failures()


def test_import_check_sends_every_import_to_the_template_env(setup: Setup) -> None:
    write(code(setup, "agents"), "from os.path import join\nimport json\n")
    setup.verify()
    assert any("importlib.import_module" in c for c in setup.runner.calls)


def test_rejects_function_over_the_line_limit(setup: Setup) -> None:
    body = "".join(f"    x{i} = {i}\n" for i in range(45))
    write(code(setup, "agents"), f"def too_long() -> None:\n{body}")
    assert "function 'too_long' is 46 lines (limit 40)" in setup.failures()


def test_rejects_file_over_the_line_limit(setup: Setup) -> None:
    write(code(setup, "agents"), "".join(f"VALUE_{i} = {i}\n" for i in range(301)))
    assert "301 lines (limit 300)" in setup.failures()


def test_rejects_forbidden_literals(setup: Setup) -> None:
    write(
        code(setup, "agents"), 'URL = "https://example.invalid/api"\nMODEL = "gpt-4o"\n'
    )
    text = setup.failures()
    assert text.count("[hard-coding]") == 2


def test_docstrings_may_mention_urls(setup: Setup) -> None:
    write(code(setup, "agents"), '"""See https://example.invalid for details."""\n')
    assert "[hard-coding]" not in setup.failures()


def test_rejects_example_spec_content(setup: Setup) -> None:
    leaked = "You answer the fixture question in one short sentence."
    write(code(setup, "agents"), f'PROMPT = "{leaked}"\n')
    assert "[spec-agnostic] content of single_agent.yaml" in setup.failures()


def test_rejects_duplicated_code(setup: Setup) -> None:
    setup.runner.real_pylint = True
    block = "".join(f"    step_{i} = compute({i}) + {i}\n" for i in range(14))
    write(code(setup, "agents"), f"def first() -> int:\n{block}    return 1\n")
    write(code(setup, "evaluation"), f"def second() -> int:\n{block}    return 2\n")
    assert "[dry] duplicated code found" in setup.failures()


def test_rejects_gitignore_missing_entry(setup: Setup) -> None:
    write(setup.template / ".gitignore", ".venv/\n")
    text = setup.failures()
    assert "[hygiene] .gitignore is missing '.env'" in text and "'runs/'" in text


def test_rejects_env_example_that_does_not_match_settings(setup: Setup) -> None:
    dropped = setup.runner.fields[0]  # a field Settings no longer has
    setup.runner.fields = [*setup.runner.fields[1:], "extra_field"]
    text = setup.failures()
    assert "'EXTRA_FIELD' is missing from .env.example" in text
    assert f".env.example has '{dropped}', which is not a Settings field" in text
    assert f"Settings lacks the contract variable '{dropped}'" in text


def test_rejects_env_example_with_values_and_key_like_strings(setup: Setup) -> None:
    path = setup.template / ".env.example"
    path.write_text(
        path.read_text().replace("OPENAI_API_KEY=", "OPENAI_API_KEY=abc", 1)
    )
    write(setup.template / "README.md", "token " + "ghp_" + "a" * 20 + "\n")
    text = setup.failures()
    assert "sets a value for OPENAI_API_KEY" in text
    assert "README.md contains a key-like string" in text


def test_rejects_template_spec_that_differs_from_the_schema(setup: Setup) -> None:
    setup.runner.schema = json.dumps({"title": "Different"})
    assert "[spec-schema]" in setup.failures()


def test_failing_contract_test_is_reported(setup: Setup) -> None:
    setup.runner.fail_when["contract_tests"] = CommandResult(1, "1 failed in 0.1s", "")
    text = setup.failures()
    assert "[contract-tests]" in text and "1 failed" in text


def test_failing_uv_steps_are_each_reported(setup: Setup) -> None:
    for needle in (
        "lock --check",
        "sync --locked",
        "ruff check",
        "mypy --strict",
        "pytest tests",
    ):
        setup.runner.fail_when[needle] = CommandResult(1, "", f"boom {needle}")
    text = setup.failures()
    for tag in ("[lock]", "[sync]", "[ruff]", "[mypy]", "[own-tests]"):
        assert tag in text


def test_missing_contract_tests_directory(setup: Setup) -> None:
    (setup.settings.contract_tests_dir / FRAMEWORK.value).rmdir()
    assert "[contract-tests]" in setup.failures()


def test_all_failures_are_reported_at_once(setup: Setup) -> None:
    write(setup.template / "plan.json", "{}")
    write(setup.template / ".gitignore", "")
    write(code(setup, "agents"), 'URL = "https://example.invalid"\n')
    setup.runner.fail_when["pytest tests"] = CommandResult(1, "", "own test failed")
    report = setup.verify()
    tags = {f.split("]")[0] for f in report.failures}
    assert {"[files", "[hygiene", "[hard-coding", "[own-tests"} <= tags


def test_not_a_template_directory(tmp_path: Path) -> None:
    settings = make_settings_for(tmp_path)
    report = verify_template(
        settings, Framework.strands, False, ScriptedRunner(settings)
    )
    assert not report.passed and "not a template" in report.failures[0]


def test_cli_reports_configuration_problems(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("APP_ENV", "API_PORT"):
        monkeypatch.delenv(name, raising=False)
    assert main(["--framework", "maf"]) == 2


def test_load_settings_error_is_a_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from adaptive_planner.settings import load_settings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_ENV", raising=False)
    with pytest.raises(ConfigError):
        load_settings()


# ---- code check helpers ----


def test_code_helpers(tmp_path: Path) -> None:
    path = tmp_path / "m.py"
    path.write_text(
        '"""Doc."""\nimport a.b\nfrom c.d import e, f\nfrom . import local\n\n\n'
        'def fn() -> str:\n    """Fn doc."""\n    return "value"\n'
    )
    assert imported_names(path) == [("a.b", []), ("c.d", ["e", "f"])]
    assert [v for _, v in string_literals(path)] == ["value"]
    assert size_violations([path], 300, 40) == []
    assert "limit 3" in size_violations([path], 3, 40)[0]


def test_relative_settings_paths_become_absolute_for_child_commands(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: commands run inside the template folder, so relative paths broke."""
    base = setup.settings.templates_dir.parent
    monkeypatch.chdir(base)
    relative = setup.settings.model_copy(
        update={
            "templates_dir": Path("templates"),
            "contract_tests_dir": Path("contract_tests"),
        }
    )
    report = verify_template(
        relative, FRAMEWORK, False, setup.runner, lambda: CLOCK_TIME
    )
    assert report.passed, report.failures
    contract_call = next(
        c for c in setup.runner.calls if "contract_tests" in c and "pytest" in c
    )
    target = contract_call.split("pytest ")[1].split(" ")[0]
    assert Path(target).is_absolute()
    passed_dirs = [e for e in setup.runner.envs if "TEMPLATE_DIR" in e]
    assert passed_dirs and all(
        Path(e["TEMPLATE_DIR"]).is_absolute() for e in passed_dirs
    )
    assert all(Path(e["CONTRACT_SPECS_DIR"]).is_absolute() for e in passed_dirs)


def test_child_commands_do_not_inherit_the_parent_virtual_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from adaptive_planner.commands import run_command

    monkeypatch.setenv("VIRTUAL_ENV", "parent-env")
    code = "import os; print(os.environ.get('VIRTUAL_ENV', 'unset'))"
    result = run_command([sys.executable, "-c", code], tmp_path, None, 60)
    assert result.ok and result.stdout.strip() == "unset"
