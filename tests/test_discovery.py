import pytest

from adaptive_planner.discovery import clear_cache, discover_models
from adaptive_planner.errors import ConfigError, ProviderError
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings
from tests.factories import fake_adapter, write_models_file

OPENAI = Provider.openai


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    clear_cache()


async def test_eligible_unclassified_stale(settings: Settings) -> None:
    write_models_file(
        settings,
        OPENAI,
        [{"id": "a"}, {"id": "b"}, {"id": "off", "enabled": False}, {"id": "gone"}],
    )
    adapters = {OPENAI: fake_adapter(OPENAI, ["a", "b", "off", "new"])}
    result = await discover_models(settings, [OPENAI], adapters=adapters)
    entry = result.providers[0]
    assert [m.id for m in entry.eligible] == ["a", "b"]
    assert entry.unclassified == ["new"]
    assert entry.stale == ["gone"]
    assert not entry.models_file_only


async def test_non_listing_provider_uses_models_file(settings: Settings) -> None:
    write_models_file(settings, OPENAI, [{"id": "a"}, {"id": "off", "enabled": False}])
    adapters = {OPENAI: fake_adapter(OPENAI, [], listing=False)}
    entry = (await discover_models(settings, [OPENAI], adapters=adapters)).providers[0]
    assert [m.id for m in entry.eligible] == ["a"]
    assert entry.models_file_only


async def test_empty_eligible_names_provider_and_file(settings: Settings) -> None:
    write_models_file(settings, OPENAI, [{"id": "a"}])
    adapters = {OPENAI: fake_adapter(OPENAI, ["other"])}
    with pytest.raises(ConfigError, match=r"openai.*openai\.models"):
        await discover_models(settings, [OPENAI], adapters=adapters)


async def test_listing_failure_raises_without_fallback_or_secret(
    settings: Settings,
) -> None:
    write_models_file(settings, OPENAI, [{"id": "a"}])

    async def boom(_: Settings) -> list[str]:
        raise RuntimeError("bad key sk-secret-123")

    adapters = {OPENAI: fake_adapter(OPENAI, boom)}
    with pytest.raises(ProviderError) as info:
        await discover_models(settings, [OPENAI], adapters=adapters)
    assert "sk-secret-123" not in str(info.value)
    # the explicit toggle is the only way to use .models alone
    result = await discover_models(
        settings, [OPENAI], models_only=[OPENAI], adapters=adapters
    )
    assert result.providers[0].models_file_only


async def test_cache_respects_ttl(settings: Settings) -> None:
    write_models_file(settings, OPENAI, [{"id": "a"}])
    calls: list[int] = []

    async def count(_: Settings) -> list[str]:
        calls.append(1)
        return ["a"]

    adapters = {OPENAI: fake_adapter(OPENAI, count)}
    await discover_models(settings, [OPENAI], adapters=adapters)
    await discover_models(settings, [OPENAI], adapters=adapters)
    assert len(calls) == 1  # ttl is 60 in the test settings
    expired = settings.model_copy(update={"models_cache_ttl_seconds": 0})
    await discover_models(expired, [OPENAI], adapters=adapters)
    assert len(calls) == 2


async def test_two_providers_and_duplicates(settings: Settings) -> None:
    write_models_file(settings, OPENAI, [{"id": "a"}])
    write_models_file(settings, Provider.anthropic, [{"id": "c", "rank": 5}])
    adapters = {
        OPENAI: fake_adapter(OPENAI, ["a"]),
        Provider.anthropic: fake_adapter(Provider.anthropic, ["c"]),
    }
    result = await discover_models(
        settings, [OPENAI, Provider.anthropic, OPENAI], adapters=adapters
    )
    assert [m.id for m in result.eligible()] == ["a", "c"]
