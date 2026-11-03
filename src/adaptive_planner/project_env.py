"""The environment of a generated project's process (section 16.6).

Built from the app's Settings, passed in the process environment and never written to disk.
Only the credentials of the providers the spec uses are included.
"""

import os
from collections.abc import Iterable, Mapping

from adaptive_planner.contract import (
    AMBIENT_CREDENTIAL_NAMES,
    BASE_ENV_NAMES,
    BASE_ENV_PREFIXES,
    RUNTIME_VARIABLES,
)
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import ModelRef, Provider
from adaptive_planner.settings import Settings

# Runtime variables that are not plain Settings fields of the same name.
_NOT_SETTINGS = frozenset({"SPEC_PATH", "EVAL_JUDGE_PROVIDER", "EVAL_JUDGE_MODEL_ID"})


def _text(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    raw = getter() if getter else getattr(value, "value", value)
    if isinstance(raw, bool):
        return str(raw).lower()
    return str(raw)


def base_environment(environ: Mapping[str, str]) -> dict[str, str]:
    return {
        k: v
        for k, v in environ.items()
        if k.upper() in BASE_ENV_NAMES or k.upper().startswith(BASE_ENV_PREFIXES)
    }


def project_environment(
    settings: Settings,
    providers: Iterable[Provider],
    judge: ModelRef | None = None,
    environ: Mapping[str, str] | None = None,
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> dict[str, str]:
    """The complete environment for one generated-project process."""
    host = os.environ if environ is None else environ
    used = list(dict.fromkeys(providers))
    env = base_environment(host)
    for name in RUNTIME_VARIABLES:
        if name not in _NOT_SETTINGS:
            text = _text(getattr(settings, name.lower()))
            if text is not None:
                env[name] = text
    if judge is not None:
        env["EVAL_JUDGE_PROVIDER"] = judge.provider.value
        env["EVAL_JUDGE_MODEL_ID"] = judge.id
    for provider in used:
        for field in adapters[provider].credential_settings:
            text = _text(getattr(settings, field))
            if text is not None:
                env[field.upper()] = text
        for name in AMBIENT_CREDENTIAL_NAMES.get(provider, ()):
            if name in host:
                env[name] = host[name]
    return env
