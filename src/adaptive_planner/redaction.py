"""Secret redaction for every text that leaves the app (logs, errors, subprocess output)."""

from collections.abc import Iterable, Mapping

from pydantic import SecretStr

from adaptive_planner.settings import Settings

REDACTED = "[redacted]"
# Environment variable names (of a child process) whose values are secrets.
SECRET_NAME_WORDS = ("SECRET", "KEY", "TOKEN", "PASSWORD")


def redact(text: str, secrets: Iterable[str]) -> str:
    """Replace every non-empty secret value found in `text`."""
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return text


def secret_values(
    settings: Settings, env: Mapping[str, str] | None = None
) -> list[str]:
    """Every configured secret, plus secret-looking values of a child environment."""
    values = [getattr(settings, name) for name in type(settings).model_fields]
    found = [v.get_secret_value() for v in values if isinstance(v, SecretStr)]
    if env:
        found += [
            v for k, v in env.items() if any(w in k.upper() for w in SECRET_NAME_WORDS)
        ]
    return found
