"""Fake MAF chat client: replies are scripted; it never touches the network."""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from agent_framework import BaseChatClient, ChatResponse, Message


class FakeChatClient(BaseChatClient):
    """Returns each scripted text in turn (the last one repeats). Records every call."""

    def __init__(
        self, replies: list[str], delay: float = 0.0, fail: bool = False
    ) -> None:
        super().__init__()
        self.replies = replies
        self.delay = delay
        self.fail = fail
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
        index = min(len(self.calls) - 1, len(self.replies) - 1)

        async def respond() -> ChatResponse:
            if self.fail:
                raise RuntimeError("401 bad key sk-secret-123")
            await asyncio.sleep(self.delay)
            return ChatResponse(
                messages=[Message(role="assistant", contents=[self.replies[index]])],
                response_format=options.get("response_format"),
            )

        return respond()
