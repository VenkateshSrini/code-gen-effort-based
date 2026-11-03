"""One verified model builder per provider. Every Strands Agent gets an explicit model here.

Strands defaults to Amazon Bedrock when an Agent has no model, so an Agent must never be
created without one. Foundry has no Strands model class and is not supported.
"""

from collections.abc import Callable
from typing import Any

import boto3
from google import genai
from strands.models import BedrockModel
from strands.models.anthropic import AnthropicModel
from strands.models.gemini import GeminiModel
from strands.models.model import Model
from strands.models.openai import OpenAIModel

from agent_project.errors import ConfigError, UnsupportedProviderError
from agent_project.settings import Settings
from agent_project.spec_model import Provider

Builder = Callable[[Settings, str, float | None, int | None], Model]


def _secret(value: Any) -> str | None:  # SecretStr or None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else None


def _present(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v is not None}


def _openai(
    settings: Settings, model_id: str, temperature: float | None, max_tokens: int | None
) -> Model:
    client_args = _present(
        {"api_key": _secret(settings.openai_api_key), "base_url": settings.openai_base_url}
    )
    params = _present({"temperature": temperature, "max_tokens": max_tokens})
    return OpenAIModel(client_args=client_args, model_id=model_id, params=params)


def _anthropic(
    settings: Settings, model_id: str, temperature: float | None, max_tokens: int | None
) -> Model:
    if max_tokens is None:
        raise ConfigError(
            "Anthropic models need max_tokens: set max_output_tokens on the agent in the spec "
            "or DEFAULT_MAX_OUTPUT_TOKENS in .env."
        )
    client_args = _present(
        {"api_key": _secret(settings.anthropic_api_key), "base_url": settings.anthropic_base_url}
    )
    return AnthropicModel(
        client_args=client_args,
        model_id=model_id,
        max_tokens=max_tokens,
        params=_present({"temperature": temperature}),
    )


def _bedrock(
    settings: Settings, model_id: str, temperature: float | None, max_tokens: int | None
) -> Model:
    session = boto3.Session(
        aws_access_key_id=_secret(settings.aws_access_key_id),
        aws_secret_access_key=_secret(settings.aws_secret_access_key),
        aws_session_token=_secret(settings.aws_session_token),
        region_name=settings.aws_region,
    )
    extra = _present({"temperature": temperature, "max_tokens": max_tokens})
    return BedrockModel(boto_session=session, model_id=model_id, **extra)


def _vertex(
    settings: Settings, model_id: str, temperature: float | None, max_tokens: int | None
) -> Model:
    client = genai.Client(
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )
    params = _present({"temperature": temperature, "max_output_tokens": max_tokens})
    return GeminiModel(client=client, model_id=model_id, params=params)


_BUILDERS: dict[Provider, Builder] = {
    Provider.openai: _openai,
    Provider.anthropic: _anthropic,
    Provider.bedrock: _bedrock,
    Provider.vertex: _vertex,
}


def supported_providers() -> set[Provider]:
    """Derived from the builder table: the single source of truth."""
    return set(_BUILDERS)


def make_model(
    settings: Settings,
    provider: Provider,
    model_id: str,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> Model:
    """An explicit model for one agent. `max_tokens` falls back to DEFAULT_MAX_OUTPUT_TOKENS."""
    builder = _BUILDERS.get(provider)
    if builder is None:
        raise UnsupportedProviderError(
            f"Provider '{provider.value}' is not supported by the Strands template."
        )
    tokens = max_tokens if max_tokens is not None else settings.default_max_output_tokens
    return builder(settings, model_id, temperature, tokens)
