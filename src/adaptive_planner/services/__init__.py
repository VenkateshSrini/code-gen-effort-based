"""The service layer: the only place logic lives (section 9.1).

API routes, UI handlers and the planner's tools all call these functions.
"""

from adaptive_planner.discovery import discover_models
from adaptive_planner.publisher import preview_repo_name
from adaptive_planner.services.catalog import get_provider_status, list_tools
from adaptive_planner.services.plans import (
    create_plan,
    estimate_cost,
    estimate_eval_cost,
    get_plan,
    plan_cost,
    plan_eval_cost,
    replan,
    update_plan,
    validate_plan,
)
from adaptive_planner.services.projects import generate_from_spec, generate_project
from adaptive_planner.services.publish import publish_project
from adaptive_planner.services.runs import (
    read_run_file,
    read_spec_text,
    run_evaluation,
    run_project,
)
from adaptive_planner.template_check import verify_template

__all__ = [
    "create_plan",
    "discover_models",
    "estimate_cost",
    "estimate_eval_cost",
    "generate_from_spec",
    "generate_project",
    "get_plan",
    "get_provider_status",
    "list_tools",
    "plan_cost",
    "plan_eval_cost",
    "preview_repo_name",
    "publish_project",
    "read_run_file",
    "read_spec_text",
    "replan",
    "run_evaluation",
    "run_project",
    "update_plan",
    "validate_plan",
    "verify_template",
]
