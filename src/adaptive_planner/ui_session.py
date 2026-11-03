"""UI session state, error type and the guard that turns failures into short messages."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from adaptive_planner.errors import (
    ConfigError,
    PlanNotFoundError,
    PlanValidationError,
    ProviderError,
    PublishError,
    UnsupportedProviderError,
)
from adaptive_planner.schemas import (
    Plan,
)

logger = logging.getLogger(__name__)

USER_ERRORS = (
    ConfigError,
    PlanNotFoundError,
    PlanValidationError,
    ProviderError,
    PublishError,
    UnsupportedProviderError,
)


GENERIC = "Something went wrong. Check the server log."


Updates = dict[str, Any]


class UiError(Exception):
    """A short message for the user (never a stack trace, never a secret)."""


@dataclass
class Session:
    plan: Plan | None = None  # the last saved (valid) plan
    draft: Plan | None = None  # what the user is editing
    errors: bool = False
    models: list[str] = field(default_factory=list)  # eligible "provider/id" choices
    repo_name: str = ""  # the exact name shown to the user for publishing
    generated: bool = False


def guarded(
    handler: Callable[..., Awaitable[tuple[Session, Updates]]],
) -> Callable[..., Awaitable[tuple[Session, Updates]]]:
    """Turn any failure into one short UiError."""

    async def call(*args: Any) -> tuple[Session, Updates]:  # form values
        try:
            return await handler(*args)
        except UiError:
            raise
        except USER_ERRORS as error:
            raise UiError(str(error)) from None
        except ValidationError as error:
            raise UiError(f"Invalid value: {error.errors()[0]['msg']}") from None
        except Exception:  # last resort: details go to the log only
            logger.exception("ui handler failed")
            raise UiError(GENERIC) from None

    return call


def need_plan(session: Session) -> Plan:
    if session.plan is None:
        raise UiError("Create a plan first.")
    return session.plan
