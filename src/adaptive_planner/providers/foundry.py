from agent_framework.foundry import FoundryChatClient
from azure.ai.projects.aio import AIProjectClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncCredential

from adaptive_planner.providers.base import Adapter, ChatClient
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings


async def _list_model_ids(settings: Settings) -> list[str]:
    """Deployment names: that is what a Foundry client takes as the model."""
    async with (
        AsyncCredential() as credential,
        AIProjectClient(
            endpoint=str(settings.foundry_project_endpoint), credential=credential
        ) as client,
    ):
        return [deployment.name async for deployment in client.deployments.list()]


def _make_client(settings: Settings, model_id: str) -> ChatClient:
    return FoundryChatClient(
        model=model_id,
        project_endpoint=settings.foundry_project_endpoint,
        credential=DefaultAzureCredential(),
    )


ADAPTER = Adapter(
    Provider.foundry,
    True,
    ("foundry_project_endpoint",),
    ("foundry_project_endpoint",),
    _list_model_ids,
    _make_client,
)
