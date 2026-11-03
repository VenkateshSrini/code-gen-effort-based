"""The adapter record shared by every provider module."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from agent_framework import SupportsChatGetResponse

from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings

# MAF chat client; every agent is `agent_framework.Agent(client, ...)`.
ChatClient = SupportsChatGetResponse[Any]


@dataclass(frozen=True)
class Adapter:
    provider: Provider
    supports_listing: bool
    required_settings: tuple[str, ...]
    credential_settings: tuple[str, ...]  # every credential variable it can use
    list_model_ids: Callable[[Settings], Awaitable[list[str]]]
    make_maf_chat_client: Callable[[Settings, str], ChatClient]


def secret(value: object) -> str | None:
    """Unwrap a SecretStr (or None) for a client constructor."""
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else None
