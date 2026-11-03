import json
from pathlib import Path

import pytest
import yaml

from agent_project.agents import run_topology, run_traced
from agent_project.cli import eval_cli, run_cli
from agent_project.errors import ConfigError, RequestLimitError, UnsupportedProviderError
from agent_project.providers import make_model, supported_providers
from agent_project.settings import Settings, load_settings, require_credentials
from agent_project.spec_model import Provider, load_spec
from agent_project.telemetry import strip_content
from tests.conftest import SPEC, TEAM_SPEC, FakeModel, make_settings, patch_models

ROOT = Path(__file__).resolve().parent.parent


def write(tmp_path: Path, text: str, name: str = "spec.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_spec_loads(spec_file: Path) -> None:
    assert [a.name for a in load_spec(spec_file).agents] == ["solo"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("    tools: []\n    model:", "    tools: []\n    bogus: 1\n    model:", "agents.0.bogus"),
        ("Say hello to {person}", "Say hello to {person} {other}", "undeclared placeholders"),
        ("spec_version: 1", "spec_version: 7", "unsupported spec_version"),
        ("project_name: Test project", "project_name: no", "project_name"),
        ("entry_agent: solo", "entry_agent: nobody", "entry_agent"),
    ],
)
def test_invalid_specs_are_rejected_with_the_field(
    tmp_path: Path, old: str, new: str, expected: str
) -> None:
    assert old in SPEC
    with pytest.raises(ConfigError, match=expected):
        load_spec(write(tmp_path, SPEC.replace(old, new, 1)))


def test_json_specs_are_accepted(tmp_path: Path) -> None:
    text = json.dumps(yaml.safe_load(SPEC))
    assert load_spec(write(tmp_path, text, "spec.json")).project_name == "Test project"


def test_env_example_matches_settings() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    keys = {ln.split("=", 1)[0] for ln in lines if ln and not ln.startswith("#")}
    assert keys == {name.upper() for name in Settings.model_fields}
    assert all(ln.split("=", 1)[1] == "" for ln in lines if ln and not ln.startswith("#"))


def test_missing_settings_are_reported_together(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RUNS_DIRNAME")
    monkeypatch.delenv("AGENT_MAX_REQUESTS")
    with pytest.raises(ConfigError) as info:
        load_settings()
    assert "RUNS_DIRNAME" in str(info.value) and "AGENT_MAX_REQUESTS" in str(info.value)
    assert "fake-key-for-tests" not in str(info.value)


def test_credentials_error_is_one_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AWS_REGION")
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT")
    with pytest.raises(ConfigError) as info:
        require_credentials(make_settings(), [Provider.bedrock, Provider.vertex])
    assert "AWS_REGION" in str(info.value) and "GOOGLE_CLOUD_PROJECT" in str(info.value)


def test_every_supported_provider_builds_a_model_offline() -> None:
    settings = make_settings()
    assert supported_providers() == {
        Provider.openai,
        Provider.anthropic,
        Provider.bedrock,
        Provider.vertex,
    }
    for provider in supported_providers():
        assert make_model(settings, provider, "fake-model-1") is not None


def test_foundry_is_unsupported_with_a_clear_message() -> None:
    with pytest.raises(UnsupportedProviderError, match="foundry"):
        make_model(make_settings(), Provider.foundry, "fake-model-1")


def test_anthropic_needs_a_token_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEFAULT_MAX_OUTPUT_TOKENS")
    with pytest.raises(ConfigError, match="DEFAULT_MAX_OUTPUT_TOKENS"):
        make_model(make_settings(), Provider.anthropic, "fake-model-1")
    assert (
        make_model(make_settings(), Provider.anthropic, "fake-model-1", max_tokens=100) is not None
    )


async def test_single_agent_run_returns_text(spec_file: Path, fake_model: FakeModel) -> None:
    assert await run_topology(load_spec(spec_file), {"person": "Ann"}) == "Hello Ann"
    assert await run_topology(load_spec(spec_file), "Ann") == "Hello Ann"
    assert "Say hello to Ann" in fake_model.prompts[0]


async def test_missing_input_names_agent_and_key(spec_file: Path, fake_model: FakeModel) -> None:
    with pytest.raises(ConfigError, match="solo.*person"):
        await run_topology(load_spec(spec_file), {"wrong": "x"})


async def test_orchestrator_calls_the_worker_as_a_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = FakeModel("lead final", tool_script=[("helper", {"task": "do it"})])
    helper = FakeModel("helper result")
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": helper})
    run = await run_traced(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})
    assert run.output == "lead final" and run.tool_calls == ["helper"]
    assert any("Help with do it" in p for p in helper.prompts)


async def test_request_cap_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_REQUESTS", "1")
    lead = FakeModel("lead final", tool_script=[("helper", {"task": "do it"})])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": FakeModel("helper result")})
    with pytest.raises(RequestLimitError, match="AGENT_MAX_REQUESTS"):
        await run_topology(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})


async def test_a_failing_worker_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(FakeModel):
        async def stream(self, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            raise RuntimeError("worker exploded")
            yield {}

    lead = FakeModel("lead final", tool_script=[("helper", {"task": "do it"})])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": Broken()})
    with pytest.raises(Exception, match="worker exploded"):
        await run_topology(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})


def test_content_is_stripped_but_usage_is_kept() -> None:
    span = {
        "attributes": {
            "gen_ai.usage.prompt_tokens": 3,
            "gen_ai.input.messages": "secret text",
            "gen_ai.agent.name": "a",
        },
        "events": [
            {"name": "gen_ai.user.message"},
            {"name": "gen_ai.choice"},
            {"name": "other_event"},
        ],
    }
    cleaned = strip_content(span)
    assert cleaned["attributes"] == {"gen_ai.usage.prompt_tokens": 3, "gen_ai.agent.name": "a"}
    assert [e["name"] for e in cleaned["events"]] == ["other_event"]


def test_validate_only_calls_no_model(spec_file: Path, fake_model: FakeModel) -> None:
    result = run_cli(["--spec", str(spec_file), "--validate-only"])
    assert result.exit_code == 0 and "spec ok" in result.stdout
    assert fake_model.requests == 0


def test_run_prints_output_and_errors_are_short(spec_file: Path, fake_model: FakeModel) -> None:
    ok = run_cli(["--spec", str(spec_file), "--input", "Ann"])
    assert ok.exit_code == 0 and ok.stdout == "Hello Ann\n"
    missing = run_cli(["--input", "Ann"])
    assert (
        missing.exit_code == 2 and "--spec" in missing.stderr and "Traceback" not in missing.stderr
    )


def test_eval_writes_two_separate_files(
    spec_file: Path, fake_model: FakeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVAL_JUDGE_PROVIDER", "openai")
    monkeypatch.setenv("EVAL_JUDGE_MODEL_ID", "judge-model-1")
    result = eval_cli(["--spec", str(spec_file)])
    assert result.exit_code == 0, result.stderr
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    results, traces = Path(values["evaluation"]), Path(values["otel"])
    assert results.exists() and traces.exists() and results != traces
    report = json.loads(results.read_text())
    assert report["cases"][0]["scores"]["output_rubric"] == pytest.approx(0.9)
    assert "fake-key-for-tests" not in results.read_text() + traces.read_text()
