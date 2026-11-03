import pytest

from adaptive_planner.effort import (
    assign_models_for_effort,
    cheapest_model,
    model_for_effort,
    strongest_model,
)
from adaptive_planner.errors import ConfigError
from adaptive_planner.files import load_policy
from adaptive_planner.schemas import Effort, ModelInfo, Provider
from tests.conftest import CONFIG
from tests.factories import agent_spec, make_plan, model_info

POLICY = load_policy(
    CONFIG / "policy.yaml"
)  # small < medium < large; low=[small], high=[large]


def pool() -> list[ModelInfo]:
    return [
        model_info("s-cheap", "small", 1, inp=1, out=2),
        model_info("s-pricey", "small", 2, inp=5, out=9),
        model_info("m-1", "medium", 5, inp=3, out=6),
        model_info("l-1", "large", 9, inp=10, out=30),
        model_info("l-2", "large", 9, inp=20, out=60, provider=Provider.anthropic),
    ]


def test_low_picks_cheapest_allowed_tier() -> None:
    assert model_for_effort(Effort.low, pool(), POLICY).id == "s-cheap"


def test_high_picks_highest_rank_in_allowed_tier_ties_by_provider_then_id() -> None:
    chosen = model_for_effort(Effort.high, pool(), POLICY)
    assert (
        chosen.id == "l-2"
    )  # rank tie with l-1: provider 'anthropic' sorts before 'openai'


def test_unknown_prices_fall_back_to_rank() -> None:
    models = [model_info("a", rank=3), model_info("b", rank=1), model_info("c", rank=2)]
    assert cheapest_model(models).id == "b"
    assert strongest_model(models).id == "a"


def test_mixed_currency_falls_back_to_rank() -> None:
    models = [
        model_info("a", rank=2, inp=1, out=1, currency="USD"),
        model_info("b", rank=1, inp=9, out=9, currency="EUR"),
    ]
    assert cheapest_model(models).id == "b"


def test_price_ties_break_by_provider_then_id() -> None:
    models = [
        model_info("z", inp=1, out=1),
        model_info("a", inp=1, out=1, provider=Provider.openai),
        model_info("m", inp=1, out=1, provider=Provider.anthropic),
    ]
    assert cheapest_model(models).id == "m"


def test_no_allowed_model_is_a_clear_error() -> None:
    only_medium = [model_info("m-1", "medium", 5)]
    with pytest.raises(ConfigError, match=r"effort 'low'.*openai.*small"):
        model_for_effort(Effort.low, only_medium, POLICY)


def test_medium_is_not_code_assigned() -> None:
    with pytest.raises(ValueError, match="planner chooses"):
        model_for_effort(Effort.medium, pool(), POLICY)


def test_code_overrides_planner_models_for_low_and_high() -> None:
    plan = make_plan(
        [agent_spec("a", "m-1"), agent_spec("b", "l-1")],
        effort=Effort.low,
        providers=[Provider.openai, Provider.anthropic],
    )
    fixed = assign_models_for_effort(plan, pool(), POLICY)
    assert {a.model.id for a in fixed.agents} == {"s-cheap"}
    assert "low:" in fixed.notes
    high = assign_models_for_effort(
        plan.model_copy(update={"effort": Effort.high}), pool(), POLICY
    )
    assert {(a.model.provider, a.model.id) for a in high.agents} == {
        (Provider.anthropic, "l-2")
    }


def test_assign_respects_plan_providers() -> None:
    plan = make_plan([agent_spec("a")], effort=Effort.high, providers=[Provider.openai])
    fixed = assign_models_for_effort(plan, pool(), POLICY)
    assert fixed.agents[0].model.id == "l-1"


def test_medium_keeps_models_and_notes_once() -> None:
    plan = make_plan([agent_spec("a", "m-1")])
    once = assign_models_for_effort(plan, pool(), POLICY)
    twice = assign_models_for_effort(once, pool(), POLICY)
    assert once.agents[0].model.id == "m-1"
    assert once.notes == twice.notes
