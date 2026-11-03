"""Strands fixtures for the shared contract suite: a fake model and the model patcher."""

import json
import os
import sys
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import pytest
from strands.models.model import Model

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

VERDICT = {"score": 1.0, "test_pass": True, "reason": "fine"}


class Recorder:
    """What the fake models saw: which models were created and which prompts were sent."""

    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []
        self.prompts: list[str] = []


class FakeModel(Model):
    """Answers every request with `reply`; answers the judge's verdict tool when offered."""

    def __init__(self, reply: str, recorder: Recorder) -> None:
        self.reply = reply
        self.recorder = recorder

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
        self.recorder.prompts += [
            b["text"] for b in messages[-1]["content"] if "text" in b
        ]
        yield {"messageStart": {"role": "assistant"}}
        names = [t["name"] for t in tool_specs or []]
        if "EvaluationOutput" in names:
            yield {
                "contentBlockStart": {
                    "start": {"toolUse": {"toolUseId": "j", "name": "EvaluationOutput"}}
                }
            }
            yield {
                "contentBlockDelta": {
                    "delta": {"toolUse": {"input": json.dumps(VERDICT)}}
                }
            }
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": self.reply}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


@pytest.fixture
def framework() -> str:
    return "strands"


@pytest.fixture
def install_fake_models(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Recorder]:
    package = next(
        p.name
        for p in (Path(os.environ["TEMPLATE_DIR"]) / "src").iterdir()
        if (p / "__init__.py").exists()
    )

    def install(reply: str) -> Recorder:
        recorder = Recorder()

        def make_model(
            settings: Any,
            provider: Any,
            model_id: str,
            temperature: Any = None,
            max_tokens: Any = None,
        ) -> FakeModel:
            recorder.created.append((provider.value, model_id))
            return FakeModel(reply, recorder)

        monkeypatch.setattr(f"{package}.providers.make_model", make_model)
        return recorder

    return install
