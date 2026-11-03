"""Cost estimation (section 14). Deterministic; the LLM never does this math."""

from adaptive_planner.results import CostLine, CostReport
from adaptive_planner.schemas import AgentSpec, EvalCase, EvalKind, ModelInfo, ModelRef

TOKENS_PER_PRICE_UNIT = 1_000_000  # prices are per million tokens (by definition)


def _find(models: list[ModelInfo], ref: ModelRef) -> ModelInfo | None:
    return next(
        (m for m in models if m.provider == ref.provider and m.id == ref.id), None
    )


def _line(name: str, agent: AgentSpec, model: ModelInfo | None, runs: int) -> CostLine:
    """Cost of `runs` runs of `agent` on `model`; cost None when a price is unknown."""
    if (
        model is None
        or model.input_price_per_mtok is None
        or model.output_price_per_mtok is None
    ):
        return CostLine(
            agent=name, currency=model.currency if model else None, cost=None
        )
    e = agent.estimate
    per_call = (
        e.input_tokens_per_call * model.input_price_per_mtok
        + e.output_tokens_per_call * model.output_price_per_mtok
    ) / TOKENS_PER_PRICE_UNIT
    return CostLine(
        agent=name, currency=model.currency, cost=runs * e.calls_per_run * per_call
    )


def _report(lines: list[CostLine]) -> CostReport:
    totals: dict[str, float] = {}
    for line in lines:  # never sum different currencies
        if line.cost is not None and line.currency is not None:
            totals[line.currency] = totals.get(line.currency, 0.0) + line.cost
    return CostReport(
        lines=lines, totals=totals, partial=any(x.cost is None for x in lines)
    )


def estimate_cost(agents: list[AgentSpec], models: list[ModelInfo]) -> CostReport:
    """Estimated cost of one run: one line per agent."""
    return _report([_line(a.name, a, _find(models, a.model), 1) for a in agents])


def estimate_eval_cost(
    agents: list[AgentSpec],
    cases: list[EvalCase],
    repetitions: int,
    models: list[ModelInfo],
    judge: ModelRef | None,
) -> CostReport:
    """Eval cost: every case x repetition runs all agents, plus one judge call per rubric case.

    Assumption: a judge call costs like the entry (first) agent's per-call estimate,
    priced with the judge model. The estimate is only as good as the planner's numbers.
    """
    runs = len(cases) * repetitions
    lines = [_line(a.name, a, _find(models, a.model), runs) for a in agents]
    judged = sum(1 for c in cases if EvalKind.output_rubric in c.kinds) * repetitions
    if judged and judge is not None:
        judge_model = _find(models, judge)
        probe = agents[0].model_copy(
            update={
                "estimate": agents[0].estimate.model_copy(update={"calls_per_run": 1})
            }
        )
        lines.append(_line("judge", probe, judge_model, judged))
    elif judged:
        lines.append(CostLine(agent="judge", currency=None, cost=None))
    return _report(lines)
