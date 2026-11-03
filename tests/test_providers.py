from pathlib import Path

import pytest
from agent_framework import Agent, BaseAgent

from adaptive_planner.errors import ConfigError
from adaptive_planner.providers import ADAPTERS, validate_credentials
from adaptive_planner.providers.bedrock import parse_ids
from adaptive_planner.providers.vertex import short_id
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings
from tests.conftest import make_settings


def test_every_provider_has_an_adapter() -> None:
    assert set(ADAPTERS) == set(Provider)
    for provider, adapter in ADAPTERS.items():
        assert adapter.provider == provider and adapter.required_settings


def test_credentials_error_aggregates_providers(settings: Settings) -> None:
    with pytest.raises(ConfigError) as info:
        validate_credentials(
            settings, [Provider.openai, Provider.vertex, Provider.openai]
        )
    text = str(info.value)
    assert "OPENAI_API_KEY" in text
    assert "GOOGLE_CLOUD_PROJECT" in text and "GOOGLE_CLOUD_LOCATION" in text
    assert text.count("openai:") == 1


def test_no_secret_in_credentials_error(tmp_path: Path) -> None:
    ok = make_settings(tmp_path, openai_api_key="sk-fake-value")
    validate_credentials(ok, [Provider.openai])
    with pytest.raises(ConfigError) as info:
        validate_credentials(ok, [Provider.openai, Provider.bedrock])
    assert "sk-fake-value" not in str(info.value)


def test_clients_build_offline_as_maf_agents(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        openai_api_key="k",
        anthropic_api_key="k",
        aws_region="us-east-1",
        aws_access_key_id="a",
        aws_secret_access_key="b",
        foundry_project_endpoint="https://foundry.invalid/api/projects/p",
        google_cloud_project="p",
        google_cloud_location="us-central1",
    )
    expected = {
        Provider.openai: "OpenAIChatClient",
        Provider.anthropic: "AnthropicClient",
        Provider.bedrock: "BedrockChatClient",
        Provider.foundry: "FoundryChatClient",
        Provider.vertex: "GeminiChatClient",
    }
    for provider, adapter in ADAPTERS.items():
        client = adapter.make_maf_chat_client(settings, "fake-small-1")
        assert type(client).__name__ == expected[provider]
        assert isinstance(Agent(client, "be brief"), BaseAgent)


def test_parsers() -> None:
    assert short_id("publishers/google/models/fake-1") == "fake-1"
    assert short_id("fake-1") == "fake-1"
    foundation = {"modelSummaries": [{"modelId": "m1"}]}
    profiles = [{"inferenceProfileId": "p1"}]
    assert parse_ids(foundation, profiles) == ["m1", "p1"]  # type: ignore[arg-type]  # minimal fakes
