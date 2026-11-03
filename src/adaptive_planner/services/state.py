"""Plan state: one JSON file per plan in STATE_DIR, written atomically (no database)."""

import os
import re
import tempfile
from pathlib import Path

from pydantic import ValidationError

from adaptive_planner.errors import PlanNotFoundError
from adaptive_planner.schemas import Plan, PlanRequest, Strict
from adaptive_planner.settings import Settings

_PLAN_ID = re.compile(r"^[A-Za-z0-9]+$")  # also blocks path traversal


class StoredPlan(Strict):
    """The plan plus the request that produced it (needed to re-plan)."""

    request: PlanRequest
    plan: Plan


def plan_path(settings: Settings, plan_id: str) -> Path:
    if not _PLAN_ID.match(plan_id):
        raise PlanNotFoundError(f"No plan with id '{plan_id}'.")
    return settings.state_dir / f"{plan_id}.json"


def save_plan(settings: Settings, stored: StoredPlan) -> None:
    path = plan_path(settings, stored.plan.plan_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temp:
            temp.write(stored.model_dump_json(indent=2))
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def load_plan(settings: Settings, plan_id: str) -> StoredPlan:
    path = plan_path(settings, plan_id)
    try:
        return StoredPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PlanNotFoundError(f"No plan with id '{plan_id}'.") from None
    except (OSError, ValidationError) as error:
        raise PlanNotFoundError(
            f"Plan '{plan_id}' cannot be read ({type(error).__name__}). "
            f"Delete {path} and create the plan again."
        ) from None
