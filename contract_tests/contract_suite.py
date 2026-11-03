"""Black-box contract checks shared by every template (prompt section 16.3.5, item 9).

Run by `verify-template` inside the template's own environment. Each framework folder
supplies the fixtures `framework` and `install_fake_models` (see its conftest.py).
No network, no real credentials.
"""

import asyncio
import importlib
import inspect
import json
import os
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

TEMPLATE_DIR = Path(os.environ["TEMPLATE_DIR"])
SPECS_DIR = Path(os.environ["CONTRACT_SPECS_DIR"])
ROOT = SPECS_DIR.parent
CONTRACT: dict[str, Any] = json.loads(
    (ROOT / "contract.json").read_text(encoding="utf-8")
)
EXPECTATIONS: dict[str, dict[str, Any]] = yaml.safe_load(
    (SPECS_DIR / "expectations.yaml").read_text(encoding="utf-8")
)
VALID = sorted(name for name, e in EXPECTATIONS.items() if e.get("valid"))
INVALID = sorted(name for name, e in EXPECTATIONS.items() if not e.get("valid"))

FAKE_SECRET = "contract-fake-secret-value"
RUNTIME_ENV = {
    "REQUEST_TIMEOUT_SECONDS": "30",
    "AGENT_MAX_REQUESTS": "50",
    "DEFAULT_MAX_OUTPUT_TOKENS": "256",
    "EVAL_REPETITIONS": "1",
    "EVAL_PASS_THRESHOLD": "0.5",
    "EVAL_JUDGE_PROVIDER": "openai",
    "EVAL_JUDGE_MODEL_ID": "fake-judge-1",
    "RUNS_DIRNAME": "runs",
    "EVAL_RESULTS_FILENAME": "eval_results.json",
    "OTEL_TRACES_FILENAME": "otel_traces.json",
    "OTEL_CAPTURE_CONTENT": "false",
}


def package_name() -> str:
    src = TEMPLATE_DIR / "src"
    return next(p.name for p in src.iterdir() if (p / "__init__.py").exists())


def module(name: str) -> ModuleType:
    return importlib.import_module(f"{package_name()}.{name}")


def fake_credential(name: str) -> str | None:
    if name.endswith("BASE_URL"):
        return None
    if name.endswith("ENDPOINT"):
        return "https://fake.invalid/api/projects/fake"
    if name.endswith(("REGION", "LOCATION")):
        return "us-east-1"
    return FAKE_SECRET


@pytest.fixture(autouse=True)
def contract_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Fake settings in the environment; run from an empty folder so no `.env` leaks in."""
    monkeypatch.chdir(tmp_path)
    assert set(CONTRACT["runtime_variables"]) - {"SPEC_PATH"} == set(RUNTIME_ENV)
    for key, value in RUNTIME_ENV.items():
        monkeypatch.setenv(key, value)
    for names in CONTRACT["credential_variables"].values():
        for name in names:
            value = fake_credential(name)
            if value is not None:
                monkeypatch.setenv(name, value)


def prepared_spec(name: str, framework: str, folder: Path) -> Path:
    """A fixture spec with its `framework` field set to the template's framework."""
    data = yaml.safe_load((SPECS_DIR / name).read_text(encoding="utf-8"))
    data["framework"] = framework
    path = folder / Path(name).name
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_modules_and_signatures_exist() -> None:
    for module_name, functions in CONTRACT["modules"].items():
        loaded = module(module_name)
        for function in functions:
            assert hasattr(loaded, function["name"]), (
                f"{module_name}.{function['name']}"
            )
            expected = function["params"]
            if expected is not None:
                found = list(
                    inspect.signature(getattr(loaded, function["name"])).parameters
                )
                assert found[: len(expected)] == expected, (
                    f"{module_name}.{function['name']}"
                )


@pytest.mark.parametrize("name", VALID)
def test_valid_specs_load(name: str, framework: str, tmp_path: Path) -> None:
    spec = module("spec_model").load_spec(prepared_spec(name, framework, tmp_path))
    assert spec.agents


@pytest.mark.parametrize("name", INVALID)
def test_invalid_specs_are_rejected_with_a_field_path(
    name: str, framework: str, tmp_path: Path
) -> None:
    expected = EXPECTATIONS[name]
    with pytest.raises(module("errors").ConfigError) as info:
        module("spec_model").load_spec(prepared_spec(name, framework, tmp_path))
    needle = expected.get("load_error_path") or expected.get("load_error_contains")
    if needle:
        assert needle in str(info.value)


def test_make_model_works_offline_for_every_supported_provider() -> None:
    providers, settings = module("providers"), module("settings").load_settings()
    supported = providers.supported_providers()
    assert supported, "a template must support at least one provider"
    for provider in supported:
        assert providers.make_model(settings, provider, "fake-model-1") is not None


def test_unsupported_providers_raise_a_clear_error() -> None:
    providers, settings = module("providers"), module("settings").load_settings()
    every = [module("spec_model").Provider(p) for p in CONTRACT["credential_variables"]]
    for provider in every:
        if provider not in providers.supported_providers():
            with pytest.raises(
                providers.UnsupportedProviderError, match=provider.value
            ):
                providers.make_model(settings, provider, "fake-model-1")


@pytest.mark.parametrize("name", VALID)
def test_every_topology_runs_with_explicit_models(
    name: str, framework: str, tmp_path: Path, install_fake_models: Callable[[str], Any]
) -> None:
    recorder = install_fake_models("fake output")
    spec = module("spec_model").load_spec(prepared_spec(name, framework, tmp_path))
    case = spec.eval_cases[0]
    output = asyncio.run(module("agents").run_topology(spec, case.input))
    assert output == "fake output"
    assert len(recorder.created) == len(spec.agents)  # one explicit model per agent
    assert sorted(recorder.created) == sorted(
        (a.model.provider.value, a.model.id) for a in spec.agents
    )
    assert any(next(iter(case.input.values())) in prompt for prompt in recorder.prompts)


def test_swapping_the_spec_changes_agents_and_prompts_without_code_changes(
    framework: str, tmp_path: Path, install_fake_models: Callable[[str], Any]
) -> None:
    counts, prompts = [], []
    for name in VALID:
        recorder = install_fake_models("fake output")
        spec = module("spec_model").load_spec(prepared_spec(name, framework, tmp_path))
        asyncio.run(module("agents").run_topology(spec, spec.eval_cases[0].input))
        counts.append(len(recorder.created))
        prompts.append(frozenset(recorder.prompts))
    assert len(set(counts)) > 1, (
        "different specs must build different numbers of agents"
    )
    assert len(set(prompts)) == len(prompts), (
        "different specs must send different prompts"
    )


def run_script(script: str, argv: list[str], monkeypatch: pytest.MonkeyPatch) -> int:
    """Run run.py or eval.py exactly as a user would, in this process."""
    monkeypatch.setattr(sys, "argv", [script, *argv])
    with pytest.raises(SystemExit) as info:
        runpy.run_path(str(TEMPLATE_DIR / script), run_name="__main__")
    return int(info.value.code or 0)


def test_validate_only_runs_as_a_subprocess_and_calls_no_model(
    framework: str, tmp_path: Path
) -> None:
    spec = prepared_spec(VALID[0], framework, tmp_path)
    done = subprocess.run(  # argument list, no shell
        [
            sys.executable,
            str(TEMPLATE_DIR / "run.py"),
            "--spec",
            str(spec),
            "--validate-only",
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "spec ok" in done.stdout


@pytest.mark.parametrize("name", VALID)
def test_run_script_prints_the_output(
    name: str,
    framework: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    install_fake_models: Callable[[str], Any],
) -> None:
    install_fake_models("fake output")
    spec = prepared_spec(name, framework, tmp_path)
    case = yaml.safe_load(spec.read_text(encoding="utf-8"))["eval_cases"][0]
    text = json.dumps(case["input"])
    (tmp_path / "input.json").write_text(text, encoding="utf-8")
    argv = ["--spec", str(spec), "--input-file", str(tmp_path / "input.json")]
    assert run_script("run.py", argv, monkeypatch) == 0
    assert "fake output" in capsys.readouterr().out


def test_eval_script_writes_two_separate_valid_files_without_secrets(
    framework: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    install_fake_models: Callable[[str], Any],
) -> None:
    install_fake_models("fake output")
    spec = prepared_spec("single_agent.yaml", framework, tmp_path)
    assert run_script("eval.py", ["--spec", str(spec)], monkeypatch) in (0, 1)
    values = dict(
        line.split("=", 1)
        for line in capsys.readouterr().out.splitlines()
        if "=" in line
    )
    results, traces = Path(values["evaluation"]), Path(values["otel"])
    assert results.exists() and traces.exists() and results != traces
    reports = module("reports")
    report = reports.EvalReport.model_validate_json(results.read_text(encoding="utf-8"))
    dump = reports.OtelDump.model_validate_json(traces.read_text(encoding="utf-8"))
    assert report.framework.value == framework and dump.framework.value == framework
    assert (
        len(report.cases) == len(spec_cases(spec)) and dump.run_id == values["run_id"]
    )
    for path in (results, traces):
        assert FAKE_SECRET not in path.read_text(encoding="utf-8")


def spec_cases(spec: Path) -> list[Any]:
    return list(yaml.safe_load(spec.read_text(encoding="utf-8"))["eval_cases"])


def test_report_models_match_the_host_schemas() -> None:
    reports = module("reports")
    for model, filename in (
        (reports.EvalReport, "eval_report"),
        (reports.OtelDump, "otel_dump"),
    ):
        committed = json.loads(
            (ROOT / f"{filename}.schema.json").read_text(encoding="utf-8")
        )
        assert json.loads(json.dumps(model.model_json_schema())) == committed, filename


def test_failures_show_a_short_message_and_never_a_secret(
    framework: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(settings: Any, provider: Any, model_id: str) -> Any:
        raise RuntimeError(f"401 unauthorized for key {FAKE_SECRET}")

    monkeypatch.setattr(f"{package_name()}.providers.make_model", broken)
    spec = prepared_spec("single_agent.yaml", framework, tmp_path)
    argv = ["--spec", str(spec), "--input", "anything"]
    assert run_script("run.py", argv, monkeypatch) != 0
    captured = capsys.readouterr()
    assert FAKE_SECRET not in captured.out + captured.err
    assert "Traceback" not in captured.err
