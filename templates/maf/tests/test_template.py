import json
from pathlib import Path
from typing import Any

import pytest

from agent_project.agents import build_agent, run_topology, run_traced
from agent_project.cli import eval_cli, run_cli
from agent_project.errors import ConfigError, RequestLimitError
from agent_project.evaluation import tools_used
from agent_project.settings import Settings, load_settings, require_credentials
from agent_project.spec_model import Provider, load_spec
from tests.conftest import SPEC, TEAM_SPEC, FakeChatClient, make_settings

ROOT = Path(__file__).resolve().parent.parent


def write(tmp_path: Path, text: str, name: str = "spec.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_spec_loads(spec_file: Path) -> None:
    spec = load_spec(spec_file)
    assert [a.name for a in spec.agents] == ["solo"]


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
    import json

    import yaml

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
    with pytest.raises(ConfigError) as info:
        require_credentials(make_settings(), [Provider.bedrock, Provider.vertex])
    text = str(info.value)
    assert "AWS_REGION" in text and "GOOGLE_CLOUD_PROJECT" in text


async def test_single_agent_run_returns_text(spec_file: Path, fake_client: FakeChatClient) -> None:
    assert await run_topology(load_spec(spec_file), {"person": "Ann"}) == "Hello Ann"
    assert await run_topology(load_spec(spec_file), "Ann") == "Hello Ann"  # plain text, one input
    assert "Say hello to Ann" in fake_client.calls[0][-1].text


async def test_missing_input_names_agent_and_key(
    spec_file: Path, fake_client: FakeChatClient
) -> None:
    with pytest.raises(ConfigError, match="solo.*person"):
        await run_topology(load_spec(spec_file), {"wrong": "x"})


def test_validate_only_calls_no_model(spec_file: Path, fake_client: FakeChatClient) -> None:
    result = run_cli(["--spec", str(spec_file), "--validate-only"])
    assert result.exit_code == 0 and "spec ok" in result.stdout
    assert fake_client.calls == []


def test_run_prints_output_and_errors_are_short(
    spec_file: Path, fake_client: FakeChatClient
) -> None:
    ok = run_cli(["--spec", str(spec_file), "--input", "Ann"])
    assert ok.exit_code == 0 and ok.stdout == "Hello Ann\n"
    missing = run_cli(["--input", "Ann"])
    assert (
        missing.exit_code == 2 and "--spec" in missing.stderr and "Traceback" not in missing.stderr
    )


def test_eval_writes_two_separate_files(spec_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeChatClient(["Hello Ann", '{"score": 0.9, "reason": "greets"}'])
    monkeypatch.setattr(
        "agent_project.providers.make_model", lambda settings, provider, model: client
    )
    monkeypatch.setenv("EVAL_JUDGE_PROVIDER", "openai")
    monkeypatch.setenv("EVAL_JUDGE_MODEL_ID", "judge-model-1")
    result = eval_cli(["--spec", str(spec_file)])
    assert result.exit_code == 0, result.stderr
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    results, traces = Path(values["evaluation"]), Path(values["otel"])
    assert results.exists() and traces.exists() and results != traces
    assert "fake-key-for-tests" not in results.read_text() + traces.read_text()


def patch_models(monkeypatch: pytest.MonkeyPatch, clients: dict[str, FakeChatClient]) -> None:
    monkeypatch.setattr(
        "agent_project.providers.make_model", lambda settings, provider, model: clients[model]
    )


async def test_orchestrator_calls_the_worker_as_a_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = FakeChatClient(["lead final"], tool_script=[("helper", {"task": "do it"})])
    helper = FakeChatClient(["helper result"])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": helper})
    run = await run_traced(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})
    assert run.output == "lead final" and tools_used(run.messages) == ["helper"]
    assert any("Help with do it" in m.text for call in helper.calls for m in call)


async def test_request_cap_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_REQUESTS", "1")
    lead = FakeChatClient(["lead final"], tool_script=[("helper", {"task": "do it"})])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": FakeChatClient(["x"])})
    with pytest.raises(RequestLimitError, match="AGENT_MAX_REQUESTS"):
        await run_topology(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})


async def test_a_failing_worker_fails_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(FakeChatClient):
        def _inner_get_response(self, **kwargs: Any) -> Any:
            raise RuntimeError("worker exploded")

    lead = FakeChatClient(["lead final"], tool_script=[("helper", {"task": "do it"})])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": Broken(["x"])})
    with pytest.raises(RuntimeError, match="worker exploded"):
        await run_topology(load_spec(write(tmp_path, TEAM_SPEC)), {"person": "Ann"})


def test_default_max_output_tokens_applies_when_the_spec_has_none(
    spec_file: Path, fake_client: FakeChatClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_MAX_OUTPUT_TOKENS", "123")
    agent = build_agent(load_spec(spec_file).agents[0], make_settings(), {})
    assert agent.default_options["max_tokens"] == 123


def test_tool_trajectory_evaluation_sees_the_worker_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = FakeChatClient(["lead final"], tool_script=[("helper", {"task": "do it"})])
    patch_models(monkeypatch, {"lead-model": lead, "helper-model": FakeChatClient(["ok"])})
    result = eval_cli(["--spec", str(write(tmp_path, TEAM_SPEC))])
    assert result.exit_code == 0, result.stderr
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    case = json.loads(Path(values["evaluation"]).read_text())["cases"][0]
    assert case["passed"] and case["tools_used"] == ["helper"]
