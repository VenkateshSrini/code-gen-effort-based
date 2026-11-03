"""Shared fixtures: environment, a fake Strands model, and a tiny spec."""

import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from strands.models.model import Model

from agent_project.settings import Settings

ENV = {
    "REQUEST_TIMEOUT_SECONDS": "30",
    "AGENT_MAX_REQUESTS": "20",
    "EVAL_REPETITIONS": "1",
    "EVAL_PASS_THRESHOLD": "0.5",
    "RUNS_DIRNAME": "runs",
    "EVAL_RESULTS_FILENAME": "results.json",
    "OTEL_TRACES_FILENAME": "traces.json",
    "OTEL_CAPTURE_CONTENT": "false",
    "DEFAULT_MAX_OUTPUT_TOKENS": "256",
    "OPENAI_API_KEY": "fake-key-for-tests",
    "ANTHROPIC_API_KEY": "fake-key-for-tests",
    "AWS_REGION": "us-east-1",
    "GOOGLE_CLOUD_PROJECT": "fake-project",
    "GOOGLE_CLOUD_LOCATION": "us-central1",
}

SPEC = """\
spec_version: 1
project_name: Test project
framework: strands
providers: [openai]
effort: medium
topology: orchestrator_worker
topology_justification: One agent.
entry_agent: solo
merge_step: null
tools: []
agents:
  - name: solo
    role: Answers.
    system_prompt: Be brief.
    user_prompt_template: "Say hello to {person}"
    inputs: [person]
    tools: []
    model: {provider: openai, id: fake-model-1}
    temperature: null
    max_output_tokens: null
    complexity: low
    model_rationale: Simple.
    estimate: {calls_per_run: 1, input_tokens_per_call: 10, output_tokens_per_call: 10}
eval_cases:
  - name: case_one
    input: {person: Ann}
    expected_output: null
    rubric: Greets the person.
    expected_tools: []
    kinds: [output_rubric]
"""

TEAM_SPEC = """spec_version: 1
project_name: Team project
framework: strands
providers: [openai]
effort: medium
topology: orchestrator_worker
topology_justification: A lead and one helper.
entry_agent: lead
merge_step: null
tools: []
agents:
  - name: lead
    role: Leads.
    system_prompt: Lead.
    user_prompt_template: "Handle {person}"
    inputs: [person]
    tools: []
    model: {provider: openai, id: lead-model}
    temperature: null
    max_output_tokens: null
    complexity: low
    model_rationale: Simple.
    estimate: {calls_per_run: 1, input_tokens_per_call: 10, output_tokens_per_call: 10}
  - name: helper
    role: Helps.
    system_prompt: Help.
    user_prompt_template: "Help with {task}"
    inputs: [task]
    tools: []
    model: {provider: openai, id: helper-model}
    temperature: null
    max_output_tokens: null
    complexity: low
    model_rationale: Simple.
    estimate: {calls_per_run: 1, input_tokens_per_call: 10, output_tokens_per_call: 10}
eval_cases:
  - name: case_one
    input: {person: Ann}
    expected_output: null
    rubric: null
    expected_tools: [helper]
    kinds: [tool_trajectory]
"""


class FakeModel(Model):
    """Answers with scripted tool calls first, then `reply`. Answers the judge's verdict tool."""

    def __init__(
        self, reply: str = "Hello Ann", tool_script: list[tuple[str, dict[str, str]]] | None = None
    ) -> None:
        self.reply = reply
        self.script = list(tool_script or [])
        self.requests = 0
        self.prompts: list[str] = []

    def update_config(self, **model_config: Any) -> None:
        pass

    def get_config(self) -> Any:
        return {}

    async def structured_output(
        self, output_model: Any, prompt: Any, system_prompt: Any = None, **kwargs: Any
    ) -> AsyncGenerator[Any, None]:
        yield {}

    async def stream(
        self,
        messages: Any,
        tool_specs: Any = None,
        system_prompt: Any = None,
        *,
        tool_choice: Any = None,
        **kwargs: Any,
    ) -> AsyncGenerator[Any, None]:
        self.requests += 1
        names = [t["name"] for t in tool_specs or []]
        texts = [b["text"] for b in messages[-1]["content"] if "text" in b]
        self.prompts += texts
        yield {"messageStart": {"role": "assistant"}}
        if "EvaluationOutput" in names:
            verdict = {"score": 0.9, "test_pass": True, "reason": "greets"}
            for event in self._tool_use("EvaluationOutput", verdict):
                yield event
        elif self.script:
            name, arguments = self.script.pop(0)
            for event in self._tool_use(name, arguments):
                yield event
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": self.reply}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}

    @staticmethod
    def _tool_use(name: str, arguments: dict[str, Any]) -> Any:
        return [
            {
                "contentBlockStart": {
                    "start": {"toolUse": {"toolUseId": f"id-{name}", "name": name}}
                }
            },
            {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(arguments)}}}},
            {"contentBlockStop": {}},
            {"messageStop": {"stopReason": "tool_use"}},
        ]


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Fake settings in the process environment, and no `.env` file to leak in."""
    monkeypatch.chdir(tmp_path)
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)


def patch_models(monkeypatch: pytest.MonkeyPatch, models: dict[str, FakeModel]) -> None:
    """make_model returns the fake registered for the requested model id."""

    def make_model(
        settings: Any, provider: Any, model_id: str, temperature: Any = None, max_tokens: Any = None
    ) -> FakeModel:
        return models[model_id]

    monkeypatch.setattr("agent_project.providers.make_model", make_model)


@pytest.fixture
def spec_file(tmp_path: Path) -> Path:
    path = tmp_path / "spec.yaml"
    path.write_text(SPEC, encoding="utf-8")
    return path


@pytest.fixture
def fake_model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    model = FakeModel()
    patch_models(monkeypatch, {"fake-model-1": model, "judge-model-1": model})
    return model


def make_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
