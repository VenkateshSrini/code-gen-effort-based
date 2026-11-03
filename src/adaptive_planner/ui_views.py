"""Pure text and table formatting for the UI (no Gradio, no services)."""

from adaptive_planner.results import CostReport, DiscoveryResult, GenerationResult
from adaptive_planner.schemas import Effort, Plan, Severity, ValidationIssue

EFFORT_DESCRIPTIONS = {
    Effort.low: "Cheapest models only. The code picks the model for every agent.",
    Effort.medium: "The planner picks the cheapest adequate model for each agent.",
    Effort.high: "Strongest models only. The code picks the model for every agent.",
}
AGENT_HEADERS = [
    "name", "role", "complexity", "provider", "model", "tools",
    "calls (estimate)", "input tokens (estimate)", "output tokens (estimate)", "cost (estimate)",
    "rationale",
]  # fmt: skip
CHECK_HEADERS = ["check", "result", "detail"]


def effort_help() -> str:
    return "\n".join(
        f"- **{e.value}**: {text}" for e, text in EFFORT_DESCRIPTIONS.items()
    )


def cost_text(report: CostReport, label: str) -> str:
    """Totals per currency, always labelled as an estimate, 'partial' when prices are unknown."""
    totals = ", ".join(
        f"{amount:.4f} {currency}" for currency, amount in report.totals.items()
    )
    partial = " (partial: some prices are unknown)" if report.partial else ""
    return f"{label} (estimate): {totals or 'price unknown'}{partial}"


def _agent_cost(report: CostReport, name: str) -> str:
    line = next((x for x in report.lines if x.agent == name), None)
    if line is None or line.cost is None:
        return "price unknown"
    return f"{line.cost:.4f} {line.currency}"


def agent_rows(plan: Plan, report: CostReport) -> list[list[str | int]]:
    return [
        [
            a.name,
            a.role,
            a.complexity.value,
            a.model.provider.value,
            a.model.id,
            ", ".join(a.tools),
            a.estimate.calls_per_run,
            a.estimate.input_tokens_per_call,
            a.estimate.output_tokens_per_call,
            _agent_cost(report, a.name),
            a.model_rationale,
        ]
        for a in plan.agents
    ]


def topology_text(plan: Plan) -> str:
    merge = f"\n\nMerge step: `{plan.merge_step}`" if plan.merge_step else ""
    return (
        f"**Topology:** {plan.topology.value}. {plan.topology_justification}{merge}\n\n"
        f"**Effort:** {plan.effort.value}. **Entry agent:** `{plan.entry_agent}`.\n\n"
        f"{plan.notes}"
    )


def issues_text(issues: list[ValidationIssue]) -> str:
    if not issues:
        return "No problems found."
    return "\n".join(
        f"- **{i.severity.value}** `{i.code}`: {i.message}" for i in issues
    )


def has_error(issues: list[ValidationIssue]) -> bool:
    return any(i.severity is Severity.error for i in issues)


def discovery_text(result: DiscoveryResult) -> str:
    lines = []
    for entry in result.providers:
        eligible = ", ".join(f"`{m.id}` ({m.tier})" for m in entry.eligible) or "none"
        source = " (.models file only)" if entry.models_file_only else ""
        lines.append(f"### {entry.provider.value}{source}\n- eligible: {eligible}")
        lines.append(
            f"- not in .models (never auto-selected): {', '.join(entry.unclassified) or 'none'}"
        )
        lines.append(
            f"- in .models but not offered by the provider (excluded): {', '.join(entry.stale) or 'none'}"
        )
    return "\n".join(lines)


def model_choices(result: DiscoveryResult) -> list[str]:
    return [f"{m.provider.value}/{m.id}" for m in result.eligible()]


def check_rows(result: GenerationResult) -> list[list[str]]:
    return [
        [c.name, "passed" if c.passed else "FAILED", c.detail] for c in result.checks
    ]
