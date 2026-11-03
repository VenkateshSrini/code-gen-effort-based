import json
from pathlib import Path

import pytest
from agent_framework import Agent, BaseAgent, FunctionTool

from adaptive_planner.cost import estimate_cost
from adaptive_planner.draft import PlanDraft
from adaptive_planner.effort import assign_models_for_effort
from adaptive_planner.errors import ConfigError, PlanValidationError, ProviderError
from adaptive_planner.files import load_policy
from adaptive_planner.planner import (
    PlannerServices,
    evaluate_draft,
    load_planner_prompt,
    make_planner_agent,
    make_planner_tools,
    run_planner,
    select_planner_model,
)
from adaptive_planner.planner_context import build_context_block, build_user_message
from adaptive_planner.schemas import (
    Effort,
    ModelInfo,
    Plan,
    PlanRequest,
    Provider,
)
from adaptive_planner.settings import Settings
from adaptive_planner.validation import validate
from tests.conftest import CONFIG, ROOT, make_settings
from tests.factories import context, draft, fake_adapter, model_info
from tests.fakes import FakeChatClient

REQUEST = PlanRequest(
    project_name="demo",
    system_prompt="Summarize articles.",
    providers=[Provider.openai],
    effort=Effort.medium,
)
ELIGIBLE = [
    model_info("fake-small-1", "small", 1, inp=1, out=2),
    model_info("fake-large-1", "large", 9, inp=10, out=30),
]


def services(eligible: list[ModelInfo] = ELIGIBLE) -> PlannerServices:
    ctx = context(eligible)
    return PlannerServices(
        list_tools=list,
        models_summary=lambda: "summary",
        validate=lambda plan: validate(plan, ctx),
        assign=lambda plan: assign_models_for_effort(plan, eligible, ctx.policy),
        cost=lambda plan: estimate_cost(plan.agents, eligible),
    )


def agent_for(client: FakeChatClient) -> Agent:
    return Agent(client, "planner instructions", name="planner")


async def run(
    client: FakeChatClient,
    request: PlanRequest = REQUEST,
    retries: int = 2,
    timeout: float = 5,
) -> Plan:
    return await run_planner(
        agent_for(client),
        request,
        "plan-1",
        services(),
        "first message",
        retries,
        timeout,
    )


async def test_valid_first_reply_returns_plan() -> None:
    client = FakeChatClient([draft().model_dump_json()])
    plan = await run(client)
    assert plan.plan_id == "plan-1" and plan.project_name == "demo"
    assert plan.agents[0].model.id == "fake-small-1" and len(client.calls) == 1


async def test_fails_then_succeeds_and_feeds_errors_back() -> None:
    bad = draft(model_id="invented-model").model_dump_json()
    client = FakeChatClient([bad, draft().model_dump_json()])
    plan = await run(client)
    assert plan.agents[0].model.id == "fake-small-1"
    assert len(client.calls) == 2
    feedback = client.calls[1][-1].text
    assert "model.ineligible" in feedback and "invented-model" in feedback
    assert [m.role for m in client.calls[1]] == ["user", "assistant", "user"]


async def test_never_succeeds_raises_with_issues() -> None:
    client = FakeChatClient([draft(model_id="invented-model").model_dump_json()])
    with pytest.raises(PlanValidationError, match="model.ineligible"):
        await run(client, retries=2)
    assert len(client.calls) == 3  # first try + 2 re-plans


async def test_unparseable_reply_is_retried() -> None:
    client = FakeChatClient(["not json at all", draft().model_dump_json()])
    plan = await run(client)
    assert plan.agents[0].name == "main" and len(client.calls) == 2


async def test_low_effort_models_are_assigned_by_code() -> None:
    request = REQUEST.model_copy(update={"effort": Effort.low})
    client = FakeChatClient([draft(model_id="fake-large-1").model_dump_json()])
    plan = await run(client, request)
    assert (
        plan.agents[0].model.id == "fake-small-1"
    )  # planner chose large; code overwrote
    assert "low:" in plan.notes


async def test_no_model_for_effort_is_fed_back_then_fails() -> None:
    request = REQUEST.model_copy(update={"effort": Effort.high})
    only_small = [model_info("fake-small-1", "small", 1)]
    client = FakeChatClient([draft().model_dump_json()])
    with pytest.raises(PlanValidationError, match="effort.no_model"):
        await run_planner(
            agent_for(client), request, "p", services(only_small), "m", 1, 5
        )


async def test_timeout_and_provider_failure_are_provider_errors() -> None:
    with pytest.raises(ProviderError, match="timed out"):
        await run(FakeChatClient([draft().model_dump_json()], delay=1), timeout=0.05)
    with pytest.raises(ProviderError) as info:
        await run(FakeChatClient(["x"], fail=True))
    assert "sk-secret-123" not in str(info.value)


def test_select_planner_model(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    models = ELIGIBLE + [
        model_info("other-9", "large", 99, provider=Provider.anthropic)
    ]
    chosen, reason = select_planner_model(settings, models)
    assert chosen.id == "fake-large-1" and "highest-rank" in reason
    explicit = make_settings(tmp_path, planner_model_id="fake-small-1")
    assert select_planner_model(explicit, models)[0].id == "fake-small-1"
    with pytest.raises(ConfigError, match="PLANNER_MODEL_ID"):
        select_planner_model(make_settings(tmp_path, planner_model_id="nope"), models)
    with pytest.raises(ConfigError, match="planner provider"):
        select_planner_model(make_settings(tmp_path, planner_provider="vertex"), models)


def test_agent_is_plain_maf_agent_with_swappable_client(settings: Settings) -> None:
    client = FakeChatClient(["x"])
    adapters = {Provider.openai: fake_adapter(Provider.openai, [])}
    object.__setattr__(
        adapters[Provider.openai], "make_maf_chat_client", lambda s, m: client
    )
    agent = make_planner_agent(settings, "fake-small-1", "inst", [], adapters)
    assert type(agent) is Agent and isinstance(agent, BaseAgent)
    assert agent.client is client


def as_json(value: PlanDraft) -> dict[str, object]:
    """What a model would send for a draft argument."""
    return value.model_dump(mode="json")


async def call(tool: FunctionTool, **arguments: object) -> str:
    result = await tool.invoke(arguments=arguments)
    return "".join(c.text or "" for c in result)


async def test_planner_tools_call_services() -> None:
    tools = {t.name: t for t in make_planner_tools(REQUEST, "p", services())}
    assert set(tools) == {
        "list_tools",
        "discover_models",
        "validate_plan",
        "estimate_cost",
    }
    assert await call(tools["discover_models"]) == "summary"
    good = await call(tools["validate_plan"], draft=as_json(draft()))
    assert good == "OK"
    bad = await call(tools["validate_plan"], draft=as_json(draft("invented-model")))
    assert "model.ineligible" in bad
    cost = await call(tools["estimate_cost"], draft=as_json(draft()))
    assert "USD" in cost
    # a schema-invalid draft never reaches the function: MAF rejects it before the call


def test_evaluate_draft_reports_bad_tool_schema_json() -> None:
    from adaptive_planner.draft import DraftToolProposal

    broken = draft().model_copy(
        update={
            "proposed_tools": [
                DraftToolProposal(
                    name="t", description="d", input_schema_json="{nope", reason="r"
                )
            ]
        }
    )
    plan, issues = evaluate_draft(broken, REQUEST, "p", services())
    assert plan is None and issues[0].code == "draft.invalid"


def test_context_block_and_prompt_file() -> None:
    policy = load_policy(CONFIG / "policy.yaml")
    block = build_context_block(
        REQUEST, [model_info("fake-small-1")], [], policy, eval_min_cases=3
    )
    assert "fake-small-1" in block and "input_price_per_mtok=unknown" in block
    assert "Summarize articles." in block and "Minimum eval cases: 3" in block
    assert "medium:" in block
    again = build_user_message(block, "make it cheaper", None)
    assert again.endswith("make it cheaper") and block in again
    prompt = load_planner_prompt(ROOT / "config" / "planner_prompt.txt")
    for pattern in policy.forbidden_literal_patterns:
        import re

        assert not re.search(pattern, prompt), pattern  # no model ids, urls or keys
    assert "{" not in prompt  # the prompt file has no placeholders


def test_missing_prompt_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="planner prompt"):
        load_planner_prompt(tmp_path / "nope.txt")


def test_draft_roundtrip_json_is_plain() -> None:
    schema = json.dumps(PlanDraft.model_json_schema())
    assert "additionalProperties" in schema  # forbids unknown keys
