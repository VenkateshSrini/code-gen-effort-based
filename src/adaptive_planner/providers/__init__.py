"""Provider adapters, one module per provider, looked up by the Provider enum."""

from adaptive_planner.errors import ConfigError
from adaptive_planner.providers import anthropic, bedrock, foundry, openai, vertex
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings, missing_fields

ADAPTERS: dict[Provider, Adapter] = {
    module.ADAPTER.provider: module.ADAPTER
    for module in (anthropic, openai, bedrock, foundry, vertex)
}


def validate_credentials(
    settings: Settings,
    providers: list[Provider],
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> None:
    """Raise one ConfigError listing every missing credential. Never prints values."""
    problems = []
    for provider in dict.fromkeys(providers):
        missing = missing_fields(settings, adapters[provider].required_settings)
        if missing:
            problems.append(f"{provider.value}: set {', '.join(missing)} in .env.")
    if problems:
        raise ConfigError("Missing provider credentials:\n" + "\n".join(problems))
