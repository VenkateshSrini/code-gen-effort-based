"""Shared fixtures: environment, a fake chat client, and a tiny spec."""

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from agent_framework import (
    BaseChatClient,
    ChatMiddlewareLayer,
    ChatResponse,
    Content,
    FunctionInvocationLayer,
    Message,
)
from agent_framework.observability import ChatTelemetryLayer

from agent_project.settings import Settings

ENV = {
    "REQUEST_TIMEOUT_SECONDS": "5",
    "AGENT_MAX_REQUESTS": "20",
    "EVAL_REPETITIONS": "1",
    "EVAL_PASS_THRESHOLD": "0.5",
    "RUNS_DIRNAME": "runs",
    "EVAL_RESULTS_FILENAME": "results.json",
    "OTEL_TRACES_FILENAME": "traces.json",
    "OTEL_CAPTURE_CONTENT": "false",
    "OPENAI_API_KEY": "fake-key-for-tests",
}

SPEC = """\
spec_version: 1
project_name: Test project
framework: maf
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
framework: maf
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


class FakeChatClient(
    FunctionInvocationLayer[Any],
    ChatMiddlewareLayer[Any],
    ChatTelemetryLayer[Any],
    BaseChatClient[Any],
):
    """Like a real client (same layers): answers with scripted tool calls first, then `reply`.

    A request that asks for a structured answer (the judge) gets a verdict.
    """

    def __init__(
        self, replies: list[str], tool_script: list[tuple[str, dict[str, str]]] | None = None
    ) -> None:
        super().__init__()
        self.replies = replies
        self.script = list(tool_script or [])
        self.calls: list[list[Message]] = []

    def _inner_get_response(
        self,
        *,
        messages: Sequence[Message],
        stream: bool,
        options: Mapping[str, Any],
        **kwargs: Any,
    ) -> Any:
        self.calls.append(list(messages))
        structured = options.get("response_format") is not None
        if structured:
            contents: list[Any] = ['{"score": 0.9, "reason": "greets"}']
        elif self.script:
            name, arguments = self.script.pop(0)
            contents = [Content.from_function_call(f"call-{name}", name, arguments=arguments)]
        else:
            contents = [self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]]

        async def respond() -> ChatResponse:
            await asyncio.sleep(0)
            return ChatResponse(
                messages=[Message(role="assistant", contents=contents)],
                response_format=options.get("response_format"),
            )

        return respond()


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Fake settings in the process environment, and no `.env` file to leak in."""
    monkeypatch.chdir(tmp_path)
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def spec_file(tmp_path: Path) -> Path:
    path = tmp_path / "spec.yaml"
    path.write_text(SPEC, encoding="utf-8")
    return path


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> FakeChatClient:
    client = FakeChatClient(["Hello Ann"])
    monkeypatch.setattr(
        "agent_project.providers.make_model", lambda settings, provider, model: client
    )
    return client


def make_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
