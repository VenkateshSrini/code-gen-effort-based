from agent_framework.gemini import GeminiChatClient
from google import genai

from adaptive_planner.providers.base import Adapter, ChatClient
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings


def short_id(name: str) -> str:
    """'publishers/google/models/<id>' -> '<id>'."""
    return name.rsplit("/", 1)[-1]


async def _list_model_ids(settings: Settings) -> list[str]:
    client = genai.Client(
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )
    try:
        pager = await client.aio.models.list()
        return [short_id(m.name) async for m in pager if m.name]
    finally:
        await client.aio.aclose()


def _make_client(settings: Settings, model_id: str) -> ChatClient:
    return GeminiChatClient(
        model=model_id,
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )


ADAPTER = Adapter(
    Provider.vertex,
    True,
    ("google_cloud_project", "google_cloud_location"),
    ("google_cloud_project", "google_cloud_location"),
    _list_model_ids,
    _make_client,
)
