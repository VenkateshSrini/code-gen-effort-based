"""The only reader of environment variables. Loaded once in `main`."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from adaptive_planner.errors import ConfigError
from adaptive_planner.schemas import Effort, Provider

ENV_FILE = ".env"  # the one place that names the settings file

PosInt = Annotated[int, Field(gt=0)]
PosFloat = Annotated[float, Field(gt=0)]

# Settings fields that are input paths and must exist at startup.
_MUST_EXIST = (
    "models_dir",
    "templates_dir",
    "contract_tests_dir",
    "policy_path",
    "tools_registry_path",
    "planner_prompt_path",
)
# Settings fields that are required only when publishing.
_PUBLISH_FIELDS = (
    "github_token",
    "github_owner",
    "github_owner_is_org",
    "git_author_name",
    "git_author_email",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_ignore_empty=True, extra="ignore", frozen=True
    )

    app_env: Literal["local", "dev", "staging", "prod"]
    api_host: str
    api_port: PosInt
    ui_mount_path: str
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    state_dir: Path
    output_dir: Path
    models_dir: Path
    templates_dir: Path
    contract_tests_dir: Path
    spec_filename: str
    spec_format: Literal["yaml", "json"]
    policy_path: Path
    tools_registry_path: Path
    planner_prompt_path: Path
    default_providers: Annotated[list[Provider], NoDecode]
    default_effort: Effort
    plan_max_retries: Annotated[int, Field(ge=0)]
    list_models_timeout_seconds: PosFloat
    request_timeout_seconds: PosFloat
    models_cache_ttl_seconds: Annotated[float, Field(ge=0)]
    agent_max_requests: PosInt
    default_max_output_tokens: PosInt | None = None

    planner_provider: Provider
    planner_model_id: str | None = None
    template_max_file_lines: PosInt
    template_max_function_lines: PosInt
    template_duplicate_min_lines: PosInt
    command_timeout_seconds: PosFloat

    github_token: SecretStr | None = None
    github_owner: str | None = None
    github_owner_is_org: bool | None = None
    github_api_base_url: str
    github_repo_visibility: Literal["private", "public"]
    repo_name_separator: str = ""
    repo_timestamp_format: str
    timestamp_tz: str
    git_author_name: str | None = None
    git_author_email: str | None = None
    git_default_branch: str

    eval_min_cases: PosInt
    eval_pass_threshold: Annotated[float, Field(ge=0, le=1)]
    eval_repetitions: PosInt
    eval_cases_path: Path | None = None
    eval_judge_provider: Provider | None = None
    eval_judge_model_id: str | None = None
    runs_dirname: str
    eval_results_filename: str
    otel_traces_filename: str
    otel_capture_content: bool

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

    @field_validator("default_providers", mode="before")
    @classmethod
    def _split_providers(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


def _format_errors(error: ValidationError) -> list[str]:
    """One line per problem. Input values are never included (they may be secrets)."""
    lines = []
    for item in error.errors(include_input=False, include_url=False):
        name = ".".join(str(p) for p in item["loc"]).upper()
        if item["type"] == "missing":
            lines.append(f"{name}: missing. Set it in .env (see .env.example).")
        else:
            lines.append(f"{name}: {item['msg']}. Fix it in .env.")
    return lines


def _missing_paths(settings: Settings) -> list[str]:
    return [
        f"{name.upper()}: path '{getattr(settings, name)}' does not exist. Fix it in .env."
        for name in _MUST_EXIST
        if not Path(getattr(settings, name)).exists()
    ]


def load_settings(env_file: str | None = None) -> Settings:
    """Load settings, or raise one ConfigError listing every problem."""
    try:
        settings = Settings(_env_file=env_file) if env_file else Settings()  # type: ignore[call-arg]  # required fields come from the environment
    except ValidationError as error:
        raise ConfigError("\n".join(_format_errors(error))) from None
    problems = _missing_paths(settings)
    if problems:
        raise ConfigError("\n".join(problems))
    return settings


def missing_fields(settings: Settings, fields: tuple[str, ...]) -> list[str]:
    return [f.upper() for f in fields if getattr(settings, f) in (None, "")]


def require_fields(settings: Settings, fields: tuple[str, ...], purpose: str) -> None:
    """Raise one ConfigError listing every missing variable. Never prints values."""
    missing = missing_fields(settings, fields)
    if missing:
        raise ConfigError(
            f"Missing for {purpose}: {', '.join(missing)}. Set them in .env."
        )


def require_publish_settings(settings: Settings) -> None:
    require_fields(settings, _PUBLISH_FIELDS, "publishing to GitHub")
