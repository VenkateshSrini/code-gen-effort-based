"""Read-only catalog services: provider status and the tool registry."""

from adaptive_planner.discovery import models_file_path
from adaptive_planner.files import load_tool_registry
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import ProviderStatus
from adaptive_planner.schemas import Provider, ToolSpec
from adaptive_planner.settings import Settings, missing_fields


def get_provider_status(
    settings: Settings, adapters: dict[Provider, Adapter] = ADAPTERS
) -> list[ProviderStatus]:
    """Which providers are usable and whether credentials are set (never their values)."""
    statuses = []
    for provider, adapter in adapters.items():
        missing = missing_fields(settings, adapter.required_settings)
        statuses.append(
            ProviderStatus(
                provider=provider,
                enabled=models_file_path(settings, provider).exists(),
                credentials_present=not missing,
                missing_credentials=missing,
            )
        )
    return statuses


def list_tools(settings: Settings) -> list[ToolSpec]:
    return load_tool_registry(settings.tools_registry_path)
