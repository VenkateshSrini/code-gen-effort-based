import pytest

from adaptive_planner.cost import estimate_cost, estimate_eval_cost
from adaptive_planner.schemas import EvalCase, EvalKind, ModelRef, Provider
from tests.factories import agent_spec, eval_case, model_info


def test_known_prices() -> None:
    models = [model_info("m", inp=3.0, out=15.0)]
    agent = agent_spec("a", "m", calls=2, tokens_in=1000, tokens_out=500)
    report = estimate_cost([agent], models)
    # 2 * (1000*3 + 500*15) / 1e6 = 0.021
    assert report.lines[0].cost == pytest.approx(0.021)
    assert report.totals == {"USD": pytest.approx(0.021)}
    assert not report.partial


def test_null_price_is_partial_and_excluded() -> None:
    models = [model_info("m", inp=3.0, out=15.0), model_info("n")]
    report = estimate_cost([agent_spec("a", "m"), agent_spec("b", "n")], models)
    assert report.lines[1].cost is None
    assert report.partial
    assert report.totals["USD"] == pytest.approx(report.lines[0].cost or 0)


def test_unknown_model_is_unpriced() -> None:
    report = estimate_cost([agent_spec("a", "missing")], [model_info("m")])
    assert report.lines[0].cost is None and report.lines[0].currency is None
    assert report.partial and report.totals == {}


def test_currencies_never_mixed() -> None:
    models = [
        model_info("m", inp=1, out=1, currency="USD"),
        model_info("e", inp=1, out=1, currency="EUR"),
    ]
    report = estimate_cost([agent_spec("a", "m"), agent_spec("b", "e")], models)
    assert set(report.totals) == {"USD", "EUR"}


def test_eval_cost_multiplies_runs_and_adds_judge() -> None:
    models = [model_info("m", inp=3.0, out=15.0), model_info("j", inp=1.0, out=1.0)]
    agent = agent_spec("a", "m", calls=2, tokens_in=1000, tokens_out=500)
    cases = [eval_case("c1"), eval_case("c2")]
    judge = ModelRef(provider=Provider.openai, id="j")
    report = estimate_eval_cost([agent], cases, 3, models, judge)
    assert report.lines[0].cost == pytest.approx(0.021 * 6)  # 2 cases x 3 repetitions
    # judge: 6 calls x (1000*1 + 500*1)/1e6
    assert report.lines[1].agent == "judge"
    assert report.lines[1].cost == pytest.approx(6 * 1500 / 1e6)


def test_eval_cost_without_judge_model_is_partial() -> None:
    models = [model_info("m", inp=1, out=1)]
    report = estimate_eval_cost([agent_spec("a", "m")], [eval_case()], 1, models, None)
    assert report.partial and report.lines[-1].agent == "judge"


def test_no_rubric_cases_means_no_judge_line() -> None:
    case = EvalCase(
        name="t",
        input={"task": "x"},
        expected_tools=["t"],
        kinds=[EvalKind.tool_trajectory],
    )
    models = [model_info("m", inp=1, out=1)]
    report = estimate_eval_cost([agent_spec("a", "m")], [case], 1, models, None)
    assert [x.agent for x in report.lines] == ["a"] and not report.partial
