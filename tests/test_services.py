from pathlib import Path

import pytest

from adaptive_planner.discovery import clear_cache
from adaptive_planner.errors import ConfigError, PlanNotFoundError, PlanValidationError
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import Effort, ModelInfo, Plan, PlanRequest, Provider
from adaptive_planner.services import (
    create_plan,
    estimate_cost,
    estimate_eval_cost,
    get_provider_status,
    list_tools,
    replan,
    update_plan,
    validate_plan,
)
from adaptive_planner.services.plans import select_judge
from adaptive_planner.services.state import (
    StoredPlan,
    load_plan,
    plan_path,
    save_plan,
)
from adaptive_planner.settings import Settings
from tests.conftest import make_settings
from tests.factories import (
    draft,
    fake_adapter,
    make_plan,
    model_info,
    write_models_file,
)
from tests.fakes import FakeChatClient

OPENAI = Provider.openai
REQUEST = PlanRequest(
    project_name="demo",
    system_prompt="Summarize articles.",
    providers=[OPENAI],
    effort=Effort.medium,
)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    clear_cache()


@pytest.fixture
def ready(tmp_path: Path) -> Settings:
    """Settings with an OpenAI key and a models file with two fake models."""
    settings = make_settings(tmp_path, openai_api_key="sk-secret-123")
    write_models_file(
        settings,
        OPENAI,
        [
            {"id": "fake-small-1", "tier": "small", "rank": 1, "in": 1, "out": 2},
            {"id": "fake-large-1", "tier": "large", "rank": 9, "in": 10, "out": 30},
        ],
    )
    return settings


def adapters_with(client: FakeChatClient) -> dict[Provider, Adapter]:
    return {
        OPENAI: fake_adapter(OPENAI, ["fake-small-1", "fake-large-1"], client=client)
    }


# ---- state ----


def test_state_roundtrip_atomic_and_safe_ids(ready: Settings) -> None:
    stored = StoredPlan(request=REQUEST, plan=make_plan())
    save_plan(ready, stored)
    assert load_plan(ready, "p1") == stored
    assert [p.name for p in ready.state_dir.iterdir()] == [
        "p1.json"
    ]  # no temp left over
    with pytest.raises(PlanNotFoundError):
        load_plan(ready, "missing")
    with pytest.raises(PlanNotFoundError):
        plan_path(ready, "../escape")


def test_corrupt_state_is_a_clear_error(ready: Settings) -> None:
    ready.state_dir.mkdir()
    (ready.state_dir / "bad.json").write_text("{not json")
    with pytest.raises(PlanNotFoundError, match="cannot be read"):
        load_plan(ready, "bad")


# ---- catalog ----


def test_provider_status_is_booleans_and_names_only(ready: Settings) -> None:
    statuses = {s.provider: s for s in get_provider_status(ready)}
    assert statuses[OPENAI].enabled and statuses[OPENAI].credentials_present
    anthropic = statuses[Provider.anthropic]
    assert not anthropic.enabled and not anthropic.credentials_present
    assert anthropic.missing_credentials == ["ANTHROPIC_API_KEY"]
    assert "sk-secret-123" not in str([s.model_dump() for s in statuses.values()])


def test_list_tools_reads_registry(ready: Settings) -> None:
    assert list_tools(ready) == []


# ---- planning ----


async def test_create_plan_saves_state_and_notes_planner_model(ready: Settings) -> None:
    client = FakeChatClient([draft().model_dump_json()])
    plan = await create_plan(ready, REQUEST, adapters_with(client))
    assert plan.agents[0].model.id == "fake-small-1"
    assert "Planner model: fake-large-1" in plan.notes  # highest-rank eligible model
    stored = load_plan(ready, plan.plan_id)
    assert stored.plan == plan and stored.request == REQUEST
    first_message = client.calls[0][-1].text
    assert "fake-large-1" in first_message and "Summarize articles." in first_message


async def test_create_plan_checks_credentials_before_any_model_call(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)  # no API key
    client = FakeChatClient([draft().model_dump_json()])
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        await create_plan(settings, REQUEST, adapters_with(client))
    assert client.calls == []


async def test_failed_planning_saves_nothing(ready: Settings) -> None:
    client = FakeChatClient([draft("invented").model_dump_json()])
    with pytest.raises(PlanValidationError):
        await create_plan(ready, REQUEST, adapters_with(client))
    assert not ready.state_dir.exists() or list(ready.state_dir.iterdir()) == []


async def test_replan_keeps_id_and_sends_feedback_and_previous_plan(
    ready: Settings,
) -> None:
    client = FakeChatClient([draft().model_dump_json()])
    adapters = adapters_with(client)
    first = await create_plan(ready, REQUEST, adapters)
    calls_before = len(client.calls)
    second = await replan(ready, first.plan_id, "make it shorter", adapters)
    assert second.plan_id == first.plan_id
    message = client.calls[calls_before][-1].text
    assert "make it shorter" in message and first.plan_id in message
    with pytest.raises(PlanNotFoundError):
        await replan(ready, "nope", "x", adapters)


async def test_validate_and_update_plan(ready: Settings) -> None:
    client = FakeChatClient([draft().model_dump_json()])
    adapters = adapters_with(client)
    plan = await create_plan(ready, REQUEST, adapters)
    assert await validate_plan(ready, plan, adapters) == []

    edited = plan.model_copy(update={"topology_justification": "edited"})
    assert await update_plan(ready, edited, adapters) == []
    assert load_plan(ready, plan.plan_id).plan.topology_justification == "edited"

    broken_agent = plan.agents[0].model_copy(
        update={"user_prompt_template": "Use {unknown}"}
    )
    broken = plan.model_copy(update={"agents": [broken_agent]})
    issues = await update_plan(ready, broken, adapters)
    assert any(i.code == "template.placeholder" for i in issues)
    assert (
        load_plan(ready, plan.plan_id).plan.topology_justification == "edited"
    )  # not saved

    with pytest.raises(PlanNotFoundError):
        await update_plan(ready, plan.model_copy(update={"plan_id": "other"}), adapters)


# ---- cost ----


async def test_estimate_cost_uses_discovered_prices(ready: Settings) -> None:
    adapters = adapters_with(FakeChatClient(["x"]))
    plan = (
        make_plan()
    )  # one agent, 1000 in / 500 out tokens, model fake-small-1 (1/2 per Mtok)
    report = await estimate_cost(ready, plan, adapters)
    assert report.totals["USD"] == pytest.approx((1000 * 1 + 500 * 2) / 1e6)
    assert not report.partial


async def test_estimate_eval_cost_includes_judge(ready: Settings) -> None:
    adapters = adapters_with(FakeChatClient(["x"]))
    report = await estimate_eval_cost(ready, make_plan(), adapters)
    assert [line.agent for line in report.lines] == ["main", "judge"]


def test_judge_selection_default_and_override(ready: Settings) -> None:
    from adaptive_planner.services.context import PlanningContext
    from tests.factories import context

    eligible: list[ModelInfo] = [model_info("a", rank=1), model_info("b", rank=7)]
    ctx = context(eligible)
    pctx = PlanningContext(eligible, ctx.policy, [], ctx)
    plan: Plan = make_plan()
    judge = select_judge(ready, plan, pctx)
    assert judge is not None and judge.id == "b"
    override = ready.model_copy(
        update={"eval_judge_provider": Provider.anthropic, "eval_judge_model_id": "j-1"}
    )
    chosen = select_judge(override, plan, pctx)
    assert chosen is not None and (chosen.provider, chosen.id) == (
        Provider.anthropic,
        "j-1",
    )
    half = ready.model_copy(update={"eval_judge_model_id": "j-1"})
    with pytest.raises(ConfigError, match="both EVAL_JUDGE_PROVIDER"):
        select_judge(half, plan, pctx)
