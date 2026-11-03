import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from adaptive_planner.errors import ConfigError
from adaptive_planner.logging_setup import JsonFormatter, configure_logging
from adaptive_planner.main import build_app, main, prepare
from adaptive_planner.settings import Settings
from tests.conftest import make_settings, settings_values
from tests.fake_services import fake_services


def env_file(root: Path, **overrides: object) -> Path:
    values = {**settings_values(root), **overrides}

    def text(v: object) -> object:
        return ",".join(map(str, v)) if isinstance(v, list) else v

    path = root / ".env"
    path.write_text(
        "\n".join(f"{k.upper()}={text(v)}" for k, v in values.items()), encoding="utf-8"
    )
    return path


def test_the_composed_app_serves_the_api_and_the_ui(settings: Settings) -> None:
    app = build_app(settings, fake_services())
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/openapi.json").status_code == 200
        assert (
            client.get(settings.ui_mount_path, follow_redirects=True).status_code == 200
        )


def test_prepare_creates_folders_and_checks_credentials(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, openai_api_key="fake-key")
    prepare(settings)
    assert settings.state_dir.is_dir() and settings.output_dir.is_dir()
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        prepare(make_settings(tmp_path))


def test_a_missing_configuration_gives_one_clear_message_and_no_stack_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env here
    assert main() == 2
    err = capsys.readouterr().err
    assert (
        "cannot start" in err and "APP_ENV: missing" in err and "Traceback" not in err
    )


def test_missing_credentials_are_listed_and_secrets_never_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file(tmp_path, anthropic_api_key="sk-printed-by-mistake")
    monkeypatch.chdir(tmp_path)
    assert main() == 2
    err = capsys.readouterr().err
    assert "OPENAI_API_KEY" in err and "sk-printed-by-mistake" not in err


def test_json_logs_for_staging_and_prod_readable_logs_for_local(tmp_path: Path) -> None:
    record = logging.LogRecord(
        "name", logging.INFO, "f.py", 1, "hello %s", ("world",), None
    )
    entry = json.loads(JsonFormatter().format(record))
    assert entry["message"] == "hello world" and entry["level"] == "INFO"
    try:
        raise ValueError("secret text sk-1234")
    except ValueError:
        import sys

        failing = logging.LogRecord(
            "n", logging.ERROR, "f.py", 1, "boom", (), sys.exc_info()
        )
    dumped = JsonFormatter().format(failing)
    assert json.loads(dumped)["exception"] == "ValueError" and "sk-1234" not in dumped
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    try:
        configure_logging(make_settings(tmp_path, app_env="prod"))
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
        configure_logging(make_settings(tmp_path, app_env="local"))
        assert not isinstance(root.handlers[0].formatter, JsonFormatter)
    finally:  # leave the global logger as we found it
        root.handlers[:] = saved
        root.setLevel(level)
