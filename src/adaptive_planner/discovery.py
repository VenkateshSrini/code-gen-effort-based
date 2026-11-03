"""Model discovery: API list intersected with the `.models` files (section 10.2)."""

import asyncio
import logging
import time
from collections.abc import Collection
from pathlib import Path

from adaptive_planner.errors import ConfigError, ProviderError
from adaptive_planner.files import Policy, load_models_file, load_policy
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import DiscoveryResult, ProviderDiscovery
from adaptive_planner.schemas import ModelInfo, Provider
from adaptive_planner.settings import Settings

logger = logging.getLogger(__name__)

# API id lists only (never eligibility, so edits to .models apply at once).
_cache: dict[Provider, tuple[float, list[str]]] = {}


def clear_cache() -> None:
    _cache.clear()


def models_file_path(settings: Settings, provider: Provider) -> Path:
    return settings.models_dir / f"{provider.value}.models"


async def _api_ids(settings: Settings, adapter: Adapter) -> list[str]:
    cached = _cache.get(adapter.provider)
    if cached and time.monotonic() - cached[0] < settings.models_cache_ttl_seconds:
        return cached[1]
    try:
        ids = await asyncio.wait_for(
            adapter.list_model_ids(settings), settings.list_models_timeout_seconds
        )
    except Exception as error:  # noqa: BLE001  # SDK errors vary; never echo their text (may hold keys)
        logger.warning(
            "Listing models failed for %s: %s", adapter.provider, type(error).__name__
        )
        raise ProviderError(
            f"Could not list models for provider '{adapter.provider.value}' "
            f"({type(error).__name__}). Check its credentials and network, or enable "
            f"'use .models only' for this provider."
        ) from None
    _cache[adapter.provider] = (time.monotonic(), ids)
    return ids


async def _discover_one(
    settings: Settings, policy: Policy, adapter: Adapter, models_only: bool
) -> ProviderDiscovery:
    path = models_file_path(settings, adapter.provider)
    declared: list[ModelInfo] = load_models_file(path, policy)
    enabled = [m for m in declared if m.enabled]
    if models_only or not adapter.supports_listing:
        eligible, unclassified, stale, file_only = enabled, [], [], True
    else:
        api = set(await _api_ids(settings, adapter))
        eligible = [m for m in enabled if m.id in api]
        known = {m.id for m in declared}
        unclassified = sorted(api - known)
        stale = sorted(known - api)
        file_only = False
    if not eligible:
        raise ConfigError(
            f"No eligible models for provider '{adapter.provider.value}'. Add or enable "
            f"models in {path} that the provider actually offers."
        )
    return ProviderDiscovery(
        provider=adapter.provider,
        eligible=eligible,
        unclassified=unclassified,
        stale=stale,
        models_file_only=file_only,
    )


async def discover_models(
    settings: Settings,
    providers: list[Provider],
    models_only: Collection[Provider] = (),
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> DiscoveryResult:
    """`models_only` is the explicit, off-by-default 'use .models only' toggle."""
    policy = load_policy(settings.policy_path)
    unique = list(dict.fromkeys(providers))
    results = await asyncio.gather(
        *(
            _discover_one(settings, policy, adapters[p], p in models_only)
            for p in unique
        )
    )
    return DiscoveryResult(providers=list(results))
