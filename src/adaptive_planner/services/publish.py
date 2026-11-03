"""Publish a generated project to GitHub: only with an explicitly confirmed repository name."""

import httpx

from adaptive_planner.commands import Runner, run_isolated
from adaptive_planner.naming import sanitize
from adaptive_planner.publisher import publish_folder
from adaptive_planner.results import PublishResult
from adaptive_planner.services.state import load_plan
from adaptive_planner.settings import Settings, require_publish_settings


async def publish_project(
    settings: Settings,
    plan_id: str,
    confirmed_name: str,
    transport: httpx.AsyncBaseTransport | None = None,
    run: Runner = run_isolated,
) -> PublishResult:
    """`confirmed_name` is the exact name the user saw and confirmed (see preview_repo_name)."""
    require_publish_settings(
        settings
    )  # first: a missing token is the most useful message
    plan = load_plan(settings, plan_id).plan
    folder = (settings.output_dir / sanitize(plan.project_name)).resolve()
    return await publish_folder(
        settings, folder, plan.project_name, confirmed_name, transport, run
    )
