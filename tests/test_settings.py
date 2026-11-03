from pathlib import Path

import pytest

from adaptive_planner.errors import ConfigError
from adaptive_planner.settings import (
    Settings,
    load_settings,
    require_fields,
    require_publish_settings,
)
from tests.conftest import ROOT, make_settings, settings_values

ENV_EXAMPLE = ROOT / ".env.example"


def _env_text(values: dict[str, object]) -> str:
    def fmt(v: object) -> object:
        return ",".join(map(str, v)) if isinstance(v, list) else v

    return "\n".join(f"{k.upper()}={fmt(v)}" for k, v in values.items())


def test_load_valid_env_file(tmp_path: Path) -> None:
    values = settings_values(tmp_path)
    values["default_providers"] = "openai, anthropic"
    env = tmp_path / ".env"
    env.write_text(_env_text(values))
    loaded = load_settings(str(env))
    assert [p.value for p in loaded.default_providers] == ["openai", "anthropic"]


def test_aggregated_errors_and_no_secret_leak(tmp_path: Path) -> None:
    values = settings_values(tmp_path)
    del values["api_host"]
    values["api_port"] = "-5"
    values["log_level"] = "LOUD"
    values["openai_api_key"] = "sk-super-secret-value"
    env = tmp_path / ".env"
    env.write_text(_env_text(values))
    with pytest.raises(ConfigError) as info:
        load_settings(str(env))
    text = str(info.value)
    assert "API_HOST: missing" in text
    assert "API_PORT" in text and "LOG_LEVEL" in text
    assert "super-secret" not in text


def test_missing_path_reported(tmp_path: Path) -> None:
    values = settings_values(tmp_path)
    values["policy_path"] = tmp_path / "nope.yaml"
    env = tmp_path / ".env"
    env.write_text(_env_text(values))
    with pytest.raises(ConfigError, match="POLICY_PATH"):
        load_settings(str(env))


def test_require_fields_lists_all_missing(settings: Settings) -> None:
    with pytest.raises(ConfigError) as info:
        require_fields(settings, ("aws_region", "foundry_project_endpoint"), "test")
    assert "AWS_REGION" in str(info.value) and "FOUNDRY_PROJECT_ENDPOINT" in str(
        info.value
    )


def test_publish_settings_required(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="GITHUB_TOKEN"):
        require_publish_settings(make_settings(tmp_path))
    ok = make_settings(
        tmp_path,
        github_token="s3cr3t-value",
        github_owner="o",
        github_owner_is_org=False,
        git_author_name="n",
        git_author_email="e@x.invalid",
    )
    require_publish_settings(ok)
    assert "s3cr3t-value" not in repr(ok)


def test_env_example_matches_settings() -> None:
    keys = {
        line.split("=", 1)[0]
        for line in ENV_EXAMPLE.read_text().splitlines()
        if line and not line.startswith("#")
    }
    assert keys == {name.upper() for name in Settings.model_fields}


def test_every_env_example_variable_has_a_one_line_comment() -> None:
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines):
        if line and not line.startswith("#"):
            assert number > 0 and lines[number - 1].startswith("# "), (
                f"{line} has no comment"
            )
