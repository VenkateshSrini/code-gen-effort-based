from agent_framework.anthropic import AnthropicClient
from anthropic import AsyncAnthropic

from adaptive_planner.providers.base import Adapter, ChatClient, secret
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings


async def _list_model_ids(settings: Settings) -> list[str]:
    client = AsyncAnthropic(
        api_key=secret(settings.anthropic_api_key),
        base_url=settings.anthropic_base_url,
        timeout=settings.list_models_timeout_seconds,
    )
    try:
        return [model.id async for model in client.models.list()]
    finally:
        await client.close()


def _make_client(settings: Settings, model_id: str) -> ChatClient:
    return AnthropicClient(
        model=model_id,
        api_key=secret(settings.anthropic_api_key),
        base_url=settings.anthropic_base_url,
    )


ADAPTER = Adapter(
    Provider.anthropic,
    True,
    ("anthropic_api_key",),
    ("anthropic_api_key", "anthropic_base_url"),
    _list_model_ids,
    _make_client,
)
