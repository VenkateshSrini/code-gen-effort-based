"""MAF fixtures for the shared contract suite: a fake chat client and the model patcher."""

import asyncio
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from agent_framework import BaseChatClient, ChatResponse, Message

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

VERDICT = json.dumps({"score": 1.0, "reason": "fine"})


class Recorder:
    """What the fake models saw: which models were created and which prompts were sent."""

    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []
        self.prompts: list[str] = []


class FakeChatClient(BaseChatClient):
    """Answers every request with `reply` (or a judge verdict when a structure is asked)."""

    def __init__(self, reply: str, recorder: Recorder) -> None:
        super().__init__()
        self.reply = reply
        self.recorder = recorder

    def _inner_get_response(
        self,
        *,
        messages: Sequence[Message],
        stream: bool,
        options: Mapping[str, Any],
        **kwargs: Any,
    ) -> Any:
        self.recorder.prompts += [m.text for m in messages if m.role == "user"]
        structured = options.get("response_format") is not None

        async def respond() -> ChatResponse:
            await asyncio.sleep(0)
            return ChatResponse(
                messages=[
                    Message(
                        role="assistant",
                        contents=[VERDICT if structured else self.reply],
                    )
                ],
                response_format=options.get("response_format"),
            )

        return respond()


@pytest.fixture
def framework() -> str:
    return "maf"


@pytest.fixture
def install_fake_models(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Recorder]:
    package = next(
        p.name
        for p in (Path(os.environ["TEMPLATE_DIR"]) / "src").iterdir()
        if (p / "__init__.py").exists()
    )

    def install(reply: str) -> Recorder:
        recorder = Recorder()

        def make_model(settings: Any, provider: Any, model_id: str) -> FakeChatClient:
            recorder.created.append((provider.value, model_id))
            return FakeChatClient(reply, recorder)

        monkeypatch.setattr(f"{package}.providers.make_model", make_model)
        return recorder

    return install
