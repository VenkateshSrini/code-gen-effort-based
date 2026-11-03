from dataclasses import replace
from pathlib import Path

import gradio as gr
import pytest

from adaptive_planner.errors import ConfigError
from adaptive_planner.results import CostReport, DiscoveryResult, ProviderDiscovery
from adaptive_planner.schemas import (
    Effort,
    Framework,
    Plan,
    Provider,
    Severity,
    ValidationIssue,
)
from adaptive_planner.service_set import Services
from adaptive_planner.settings import Settings
from adaptive_planner.ui import OUTPUT_KEYS, adapt, build_ui
from adaptive_planner.ui_actions import ActionHandlers
from adaptive_planner.ui_handlers import PlanHandlers
from adaptive_planner.ui_session import GENERIC, Session, UiError, guarded
from adaptive_planner.ui_views import (
    agent_rows,
    cost_text,
    discovery_text,
    issues_text,
)
from tests.factories import agent_spec, make_plan, model_info
from tests.fake_services import GENERATION, PLAN, async_value, fake_services


class Handlers(PlanHandlers, ActionHandlers):
    """Both handler groups together, as the layout uses them."""


def handlers(settings: Settings, services: Services | None = None) -> Handlers:
    return Handlers(settings, services or fake_services())


async def with_plan(h: Handlers) -> Session:
    session, _ = await h.create(Session(), "demo", "do things", ["openai"], "medium")
    return session


def test_the_layout_builds_with_every_button_wired(settings: Settings) -> None:
    demo = build_ui(settings, fake_services())
    assert isinstance(demo, gr.Blocks)
    assert len(OUTPUT_KEYS) == len(set(OUTPUT_KEYS))


async def test_create_fills_the_plan_view(settings: Settings) -> None:
    h = handlers(settings)
    session, updates = await h.create(
        Session(), "demo", "do things", ["openai"], "medium"
    )
    assert session.plan == PLAN and not session.errors
    assert updates["agents"][0][0] == "main" and "estimate" in updates["cost"]
    assert updates["agent_select"]["value"] == "main"
    assert updates["generate_btn"] == {"interactive": True}
    assert (
        updates["model"]["interactive"] is True
    )  # medium effort: the planner's choice is editable
    assert updates["issues"] == "No problems found."


async def test_low_and_high_effort_lock_the_model_dropdown(settings: Settings) -> None:
    low = make_plan(effort=Effort.low)
    h = handlers(settings, replace(fake_services(), create_plan=async_value(low)))
    _, updates = await h.create(Session(), "demo", "x", ["openai"], "low")
    assert updates["model"]["interactive"] is False


def edit_values(**changes: object) -> dict[str, object]:
    values: dict[str, object] = {
        "system_prompt": "new prompt", "user_template": "Do {task}", "model": "openai/fake-small-1",
        "calls": 2, "tokens_in": 100, "tokens_out": 50,
    }  # fmt: skip
    return {**values, **changes}


async def test_apply_edit_saves_a_valid_plan(settings: Settings) -> None:
    h = handlers(settings, replace(fake_services(), update_plan=async_value([])))
    session = await with_plan(h)
    session, updates = await h.apply_edit(session, "main", edit_values(), [], "[]")
    assert (
        session.plan is not None
        and session.plan.agents[0].system_prompt == "new prompt"
    )
    assert session.plan.agents[0].estimate.calls_per_run == 2
    assert updates["generate_btn"] == {"interactive": True}


async def test_errors_keep_the_old_plan_and_disable_generate(
    settings: Settings,
) -> None:
    broken = replace(
        fake_services(),
        update_plan=async_value(
            [ValidationIssue(code="x.y", message="bad", severity=Severity.error)]
        ),
    )
    h = handlers(settings, broken)
    session = await with_plan(h)
    session, updates = await h.apply_edit(
        session, "main", edit_values(system_prompt="edited"), [], "[]"
    )
    assert session.errors and session.plan == PLAN and session.draft is not None
    assert session.draft.agents[0].system_prompt == "edited"
    assert (
        updates["generate_btn"] == {"interactive": False} and "bad" in updates["issues"]
    )


async def test_model_edits_are_ignored_for_code_assigned_efforts(
    settings: Settings,
) -> None:
    low = make_plan([agent_spec("main", "fake-small-1")], effort=Effort.low)
    h = handlers(settings, replace(fake_services(), create_plan=async_value(low)))
    session, _ = await h.create(Session(), "demo", "x", ["openai"], "low")
    session, _ = await h.apply_edit(
        session, "main", edit_values(model="openai/other"), [], "[]"
    )
    assert (
        session.draft is not None and session.draft.agents[0].model.id == "fake-small-1"
    )


async def test_bad_eval_case_yaml_is_a_short_error(settings: Settings) -> None:
    h = handlers(settings)
    session = await with_plan(h)
    with pytest.raises(UiError, match="Invalid value"):
        await guarded(h.apply_edit)(session, "main", edit_values(), [], "- name: only")


async def test_generate_needs_a_plan_and_a_framework(
    settings: Settings, tmp_path: Path
) -> None:
    spec = tmp_path / "spec.yaml"
    spec.write_text("spec_version: 1\n")
    result = GENERATION.model_copy(update={"spec_file": str(spec)})
    h = handlers(
        settings, replace(fake_services(), generate_project=async_value(result))
    )
    with pytest.raises(UiError, match="Create a plan first"):
        await h.generate(Session(), "maf", [])
    session = await with_plan(h)
    with pytest.raises(UiError, match="Choose a framework"):
        await h.generate(session, None, [])
    session, updates = await h.generate(session, Framework.maf.value, [])
    assert (
        updates["gen_spec"] == "spec_version: 1\n"
        and updates["gen_checks"][0][1] == "passed"
    )
    assert updates["repo_name"] == "demo-1" and session.repo_name == "demo-1"


async def test_uploading_a_spec_skips_planning_and_says_publishing_needs_a_plan(
    settings: Settings, tmp_path: Path
) -> None:
    upload = tmp_path / "up.yaml"
    upload.write_text("spec_version: 1\n")
    h = handlers(
        settings,
        replace(
            fake_services(),
            generate_from_spec=async_value(
                GENERATION.model_copy(update={"spec_file": str(upload)})
            ),
        ),
    )
    with pytest.raises(UiError, match="Choose a spec file"):
        await h.upload_spec(Session(), None)
    session, updates = await h.upload_spec(Session(), str(upload))
    assert session.generated and "needs a plan" in updates["repo_name"]


async def test_paid_and_outward_actions_need_explicit_confirmation(
    settings: Settings,
) -> None:
    h = handlers(settings)
    session = await with_plan(h)
    session = replace(session, repo_name="demo-1")
    for action, args in (
        (h.publish, (False,)),
        (h.run, ("hi", False)),
        (h.evaluate, (False,)),
    ):
        with pytest.raises(UiError, match="confirm"):
            await action(session, *args)
    _, published = await h.publish(session, True)
    assert "https://github.example" in published["publish_result"]
    _, ran = await h.run(session, "hi", True)
    assert ran["run_output"] == "hello" and ran["run_files"] == ["o.txt"]
    _, evaluated = await h.evaluate(session, True)
    assert "100%" in evaluated["eval_result"] and len(evaluated["eval_files"]) == 2


async def test_cost_estimates_are_labelled(settings: Settings) -> None:
    h = handlers(settings)
    session = await with_plan(h)
    assert "estimate" in (await h.estimate_run(session))[1]["run_cost"]
    assert "estimate" in (await h.estimate_eval(session))[1]["eval_cost"]


async def test_reject_resets_the_session(settings: Settings) -> None:
    h = handlers(settings)
    session, updates = await h.reject(await with_plan(h))
    assert session == Session() and "rejected" in updates["status"]


async def test_errors_are_short_and_never_leak(settings: Settings) -> None:
    async def typed(*args: object) -> tuple[Session, dict[str, object]]:
        raise ConfigError("Short and useful.")

    async def unexpected(*args: object) -> tuple[Session, dict[str, object]]:
        raise RuntimeError("internal detail sk-abc /private/path")

    with pytest.raises(UiError, match="Short and useful"):
        await guarded(typed)(Session())
    with pytest.raises(UiError) as info:
        await guarded(unexpected)(Session())
    assert str(info.value) == GENERIC


async def test_adapt_turns_updates_into_component_values_and_errors_into_gradio_errors() -> (
    None
):
    async def ok(session: Session) -> tuple[Session, dict[str, object]]:
        return session, {"status": "done", "generate_btn": {"interactive": False}}

    async def fail(session: Session) -> tuple[Session, dict[str, object]]:
        raise UiError("nope")

    outputs = await adapt(ok)(Session())
    assert len(outputs) == 1 + len(OUTPUT_KEYS)
    assert outputs[1 + OUTPUT_KEYS.index("status")] == "done"
    assert outputs[1 + OUTPUT_KEYS.index("generate_btn")]["interactive"] is False
    assert outputs[1 + OUTPUT_KEYS.index("issues")] == gr.skip()
    with pytest.raises(gr.Error, match="nope"):
        await adapt(fail)(Session())


def test_views_are_labelled_and_honest_about_unknown_prices() -> None:
    partial = CostReport(lines=[], totals={"USD": 0.25}, partial=True)
    assert (
        cost_text(partial, "A run")
        == "A run (estimate): 0.2500 USD (partial: some prices are unknown)"
    )
    assert "price unknown" in cost_text(
        CostReport(lines=[], totals={}, partial=True), "A run"
    )
    plan: Plan = PLAN
    assert (
        agent_rows(plan, CostReport(lines=[], totals={}, partial=True))[0][9]
        == "price unknown"
    )
    assert issues_text([]) == "No problems found."
    found = DiscoveryResult(
        providers=[
            ProviderDiscovery(
                provider=Provider.openai,
                eligible=[model_info("fake-small-1")],
                unclassified=["new-model"],
                stale=["gone-model"],
                models_file_only=False,
            )
        ]
    )
    text = discovery_text(found)
    assert "fake-small-1" in text and "new-model" in text and "gone-model" in text
