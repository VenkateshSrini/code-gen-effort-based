from agent_framework.openai import OpenAIChatClient
from openai import AsyncOpenAI

from adaptive_planner.providers.base import Adapter, ChatClient, secret
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings


async def _list_model_ids(settings: Settings) -> list[str]:
    client = AsyncOpenAI(
        api_key=secret(settings.openai_api_key),
        base_url=settings.openai_base_url,
        timeout=settings.list_models_timeout_seconds,
    )
    try:
        return [model.id async for model in client.models.list()]
    finally:
        await client.close()


def _make_client(settings: Settings, model_id: str) -> ChatClient:
    return OpenAIChatClient(
        model=model_id,
        api_key=secret(settings.openai_api_key),
        base_url=settings.openai_base_url,
    )


ADAPTER = Adapter(
    Provider.openai,
    True,
    ("openai_api_key",),
    ("openai_api_key", "openai_base_url"),
    _list_model_ids,
    _make_client,
)
