"""The only reader of environment variables. Nothing is read at import time."""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from agent_project.errors import ConfigError
from agent_project.spec_model import Provider

PosInt = Annotated[int, Field(gt=0)]
PosFloat = Annotated[float, Field(gt=0)]

# Credential fields each provider needs (the others of that provider are optional).
REQUIRED_CREDENTIALS: dict[Provider, tuple[str, ...]] = {
    Provider.anthropic: ("anthropic_api_key",),
    Provider.openai: ("openai_api_key",),
    Provider.bedrock: ("aws_region",),
    Provider.foundry: ("foundry_project_endpoint",),
    Provider.vertex: ("google_cloud_project", "google_cloud_location"),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore", frozen=True
    )

    spec_path: Path | None = None
    request_timeout_seconds: PosFloat
    agent_max_requests: PosInt
    eval_repetitions: PosInt
    eval_pass_threshold: Annotated[float, Field(ge=0, le=1)]
    eval_judge_provider: Provider | None = None
    eval_judge_model_id: str | None = None
    runs_dirname: str
    eval_results_filename: str
    otel_traces_filename: str
    otel_capture_content: bool
    default_max_output_tokens: PosInt | None = None

    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    aws_region: str | None = None
    aws_access_key_id: SecretStr | None = None
    aws_secret_access_key: SecretStr | None = None
    aws_session_token: SecretStr | None = None
    foundry_project_endpoint: str | None = None
    google_cloud_project: str | None = None
    google_cloud_location: str | None = None


def load_settings() -> Settings:
    """Load settings, or raise one ConfigError listing every problem (never a value)."""
    try:
        return Settings()  # type: ignore[call-arg]  # required fields come from the environment
    except ValidationError as error:
        lines = []
        for item in error.errors(include_input=False, include_url=False):
            name = ".".join(str(p) for p in item["loc"]).upper()
            what = "missing" if item["type"] == "missing" else item["msg"]
            lines.append(f"{name}: {what}. Set it in .env (see .env.example).")
        raise ConfigError("\n".join(lines)) from None


def require_credentials(settings: Settings, providers: Iterable[Provider]) -> None:
    """Raise ONE error listing every missing credential of the given providers."""
    problems = []
    for provider in dict.fromkeys(providers):
        missing = [f.upper() for f in REQUIRED_CREDENTIALS[provider] if not getattr(settings, f)]
        if missing:
            problems.append(f"{provider.value}: set {', '.join(missing)} in .env.")
    if problems:
        raise ConfigError("Missing provider credentials:\n" + "\n".join(problems))


def secret_values(settings: Settings) -> list[str]:
    """Every configured secret, for redaction."""
    values = [getattr(settings, name) for name in type(settings).model_fields]
    return [v.get_secret_value() for v in values if isinstance(v, SecretStr)]
