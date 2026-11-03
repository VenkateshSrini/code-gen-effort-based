from adaptive_planner.schemas import (
    Complexity,
    Effort,
    Framework,
    Plan,
    Provider,
    Severity,
    Topology,
    ValidationIssue,
)
from adaptive_planner.validation import has_errors, placeholders, validate
from tests.factories import agent_spec, context, eval_case, make_plan, model_info


def codes(
    issues: list[ValidationIssue], severity: Severity = Severity.error
) -> set[str]:
    return {i.code for i in issues if i.severity is severity}


def test_valid_plan_has_no_errors() -> None:
    issues = validate(make_plan(), context())
    assert not has_errors(issues)


def test_rule1_duplicate_names_and_unknown_entry() -> None:
    plan = make_plan([agent_spec("a"), agent_spec("a")], entry_agent="zzz")
    assert {"agents.duplicate", "entry.unknown"} <= codes(validate(plan, context()))


def test_rule2_model_must_be_eligible_and_provider_selected() -> None:
    plan = make_plan([agent_spec("a", "not-listed")])
    assert "model.ineligible" in codes(validate(plan, context()))
    other = agent_spec("a", "x", provider=Provider.anthropic)
    eligible = [model_info("x", provider=Provider.anthropic)]
    plan2 = make_plan([other])  # plan.providers is [openai] only
    assert "model.provider" in codes(validate(plan2, context(eligible)))


def test_rule3_low_and_high_require_code_assigned_model() -> None:
    eligible = [
        model_info("s-1", "small", 1, inp=1, out=1),
        model_info("l-1", "large", 9, inp=5, out=5),
    ]
    wrong = make_plan([agent_spec("a", "l-1")], effort=Effort.low)
    assert "effort.model" in codes(validate(wrong, context(eligible)))
    right = make_plan([agent_spec("a", "s-1")], effort=Effort.low)
    assert not has_errors(validate(right, context(eligible)))
    high_wrong = make_plan([agent_spec("a", "s-1")], effort=Effort.high)
    assert "effort.model" in codes(validate(high_wrong, context(eligible)))


def test_rule3_no_model_for_effort_is_an_issue_not_a_crash() -> None:
    plan = make_plan([agent_spec("a")], effort=Effort.high)
    assert "effort.no_model" in codes(
        validate(plan, context([model_info("s-1", "small")]))
    )


def test_rule3_medium_tier_floor() -> None:
    eligible = [
        model_info("s-1", "small", 1, inp=1, out=1),
        model_info("m-1", "medium", 2, inp=2, out=2),
    ]
    low_model = make_plan([agent_spec("a", "s-1", complexity=Complexity.high)])
    assert "effort.tier" in codes(validate(low_model, context(eligible)))
    ok = make_plan([agent_spec("a", "m-1", complexity=Complexity.high)])
    assert not has_errors(validate(ok, context(eligible)))


def test_rule4_cheapest_adequate_needs_justification() -> None:
    eligible = [
        model_info("cheap", "small", 1, inp=1, out=1),
        model_info("pricey", "small", 2, inp=9, out=9),
    ]
    pricey = make_plan([agent_spec("a", "pricey")])
    assert "cost.upgrade" in codes(validate(pricey, context(eligible)))
    justified = make_plan([agent_spec("a", "pricey", upgrade="needs more rank")])
    assert not has_errors(validate(justified, context(eligible)))


def test_rule4_unknown_prices_warn_only() -> None:
    eligible = [model_info("a", rank=1), model_info("b", rank=2)]
    issues = validate(make_plan([agent_spec("x", "b")]), context(eligible))
    assert not has_errors(issues)
    assert "cost.unverifiable" in codes(issues, Severity.warning)


def test_rule5_tools_resolve_to_registry_or_proposal() -> None:
    plan = make_plan([agent_spec("a", tools=["search", "ghost"])])
    assert "tool.unknown" in codes(validate(plan, context(tools=frozenset({"search"}))))
    fixed = make_plan([agent_spec("a", tools=["search"])])
    assert "tool.unknown" not in codes(
        validate(fixed, context(tools=frozenset({"search"})))
    )
    from adaptive_planner.schemas import ToolProposal

    proposal = ToolProposal(name="ghost", description="d", input_schema={}, reason="r")
    with_proposal = make_plan(
        [agent_spec("a", tools=["ghost"])], proposed_tools=[proposal]
    )
    assert "tool.unknown" not in codes(validate(with_proposal, context()))


def test_rule6_placeholders_must_be_declared() -> None:
    plan = make_plan([agent_spec("a", template="Do {task} for {who}", inputs=["task"])])
    assert "template.placeholder" in codes(validate(plan, context()))
    bad_syntax = make_plan([agent_spec("a", template="Do {task", inputs=["task"])])
    assert "template.syntax" in codes(validate(bad_syntax, context()))


def test_placeholder_parsing() -> None:
    assert placeholders("a {x} {{literal}} {y.z} {w[0]}") == {"x", "y", "w"}


def test_rule7_topology() -> None:
    agents = [agent_spec("a"), agent_spec("b")]
    pipe = make_plan(agents, topology=Topology.pipeline, entry_agent="b")
    assert "topology.pipeline" in codes(validate(pipe, context()))
    merge_on_orch = make_plan(agents, merge_step="b")
    assert "topology.merge" in codes(validate(merge_on_orch, context()))
    no_merge = make_plan(agents, topology=Topology.parallel)
    assert "topology.merge" in codes(validate(no_merge, context()))
    entry_is_merge = make_plan(
        agents, topology=Topology.parallel, merge_step="a", entry_agent="a"
    )
    assert "topology.parallel" in codes(validate(entry_is_merge, context()))
    good = make_plan(
        agents, topology=Topology.parallel, merge_step="b", entry_agent="a"
    )
    assert not has_errors(validate(good, context()))
    good_pipe = make_plan(agents, topology=Topology.pipeline)
    assert not has_errors(validate(good_pipe, context()))


def test_rule9_eval_cases() -> None:
    few = make_plan(eval_cases=[eval_case("only")])
    assert "eval.count" in codes(validate(few, context()))
    wrong_keys = make_plan(eval_cases=[eval_case("a", other="x"), eval_case("b")])
    assert "eval.inputs" in codes(validate(wrong_keys, context()))


def test_rule10_framework_supports_provider() -> None:
    plan: Plan = make_plan(framework=Framework.strands)
    unsupported = context(supported=frozenset({Provider.anthropic}))
    assert "framework.provider" in codes(validate(plan, unsupported))
    supported = context(supported=frozenset({Provider.openai}))
    assert "framework.provider" not in codes(validate(plan, supported))
    assert not codes(validate(make_plan(), unsupported)) & {
        "framework.provider"
    }  # no framework set


def test_a8_agents_receiving_another_agents_output_declare_one_input() -> None:
    two_inputs = agent_spec("b", inputs=["x", "y"], template="{x} {y}")
    plan = make_plan([agent_spec("a"), two_inputs], topology=Topology.pipeline)
    assert "topology.inputs" in codes(validate(plan, context()))
    worker = make_plan([agent_spec("a"), two_inputs])  # orchestrator_worker
    assert "topology.inputs" in codes(validate(worker, context()))
    ok = make_plan([agent_spec("a"), agent_spec("b")], topology=Topology.pipeline)
    assert "topology.inputs" not in codes(validate(ok, context()))


def test_a8_parallel_agents_share_the_entry_inputs_and_merge_takes_one() -> None:
    agents = [
        agent_spec("a", inputs=["doc", "lang"], template="{doc} {lang}"),
        agent_spec("b", inputs=["doc"], template="{doc}"),
        agent_spec("m", inputs=["reviews"], template="{reviews}"),
    ]
    plan = make_plan(
        agents, topology=Topology.parallel, merge_step="m", entry_agent="a"
    )
    issues = [i for i in validate(plan, context()) if i.code == "topology.inputs"]
    assert [i.agent for i in issues] == [
        "b"
    ]  # b must declare doc and lang like the entry
