"""One verified model builder per provider. Every agent gets an explicit client from here."""

from collections.abc import Callable
from typing import Any

from agent_framework import SupportsChatGetResponse
from agent_framework.amazon import BedrockChatClient
from agent_framework.anthropic import AnthropicClient
from agent_framework.foundry import FoundryChatClient
from agent_framework.gemini import GeminiChatClient
from agent_framework.openai import OpenAIChatClient
from azure.identity import DefaultAzureCredential

from agent_project.errors import UnsupportedProviderError
from agent_project.settings import Settings
from agent_project.spec_model import Provider

ChatClient = SupportsChatGetResponse[Any]
Builder = Callable[[Settings, str], ChatClient]


def _secret(value: Any) -> str | None:  # SecretStr or None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else None


def _openai(settings: Settings, model_id: str) -> ChatClient:
    return OpenAIChatClient(
        model=model_id,
        api_key=_secret(settings.openai_api_key),
        base_url=settings.openai_base_url,
    )


def _anthropic(settings: Settings, model_id: str) -> ChatClient:
    return AnthropicClient(
        model=model_id,
        api_key=_secret(settings.anthropic_api_key),
        base_url=settings.anthropic_base_url,
    )


def _bedrock(settings: Settings, model_id: str) -> ChatClient:
    client = BedrockChatClient(
        model=model_id,
        region=settings.aws_region,
        access_key=_secret(settings.aws_access_key_id),
        secret_key=_secret(settings.aws_secret_access_key),
        session_token=_secret(settings.aws_session_token),
    )
    return client  # type: ignore[no-any-return]  # the class is untyped in the installed package


def _foundry(settings: Settings, model_id: str) -> ChatClient:
    return FoundryChatClient(
        model=model_id,
        project_endpoint=settings.foundry_project_endpoint,
        credential=DefaultAzureCredential(),
    )


def _vertex(settings: Settings, model_id: str) -> ChatClient:
    return GeminiChatClient(
        model=model_id,
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


_BUILDERS: dict[Provider, Builder] = {
    Provider.openai: _openai,
    Provider.anthropic: _anthropic,
    Provider.bedrock: _bedrock,
    Provider.foundry: _foundry,
    Provider.vertex: _vertex,
}


def supported_providers() -> set[Provider]:
    """Derived from the builder table: the single source of truth."""
    return set(_BUILDERS)


def make_model(settings: Settings, provider: Provider, model_id: str) -> ChatClient:
    builder = _BUILDERS.get(provider)
    if builder is None:
        raise UnsupportedProviderError(
            f"Provider '{provider.value}' is not supported by this template."
        )
    return builder(settings, model_id)
