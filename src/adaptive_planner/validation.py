"""The single plan validator (section 13). Pure: everything it needs is in the context.

Rules 1 (snake_case names) and 8 (positive integer estimates) are enforced by the
Pydantic models in `schemas.py`, so a model that exists already satisfies them.
Model, effort and cost rules live in `validation_models.py` (file size limit).
"""

from string import Formatter

from adaptive_planner.schemas import (
    Plan,
    Severity,
    Topology,
    ValidationIssue,
)
from adaptive_planner.validation_context import Subject, ValidationContext, issue
from adaptive_planner.validation_models import check_effort, check_models

__all__ = ["Subject", "ValidationContext", "has_errors", "placeholders", "validate"]


def check_agents_and_entry(subject: Subject) -> list[ValidationIssue]:
    if not subject.agents:
        return [issue("agents.empty", "The plan has no agents.")]
    issues: list[ValidationIssue] = []
    seen: set[str] = set()
    for agent in subject.agents:
        if agent.name in seen:
            issues.append(
                issue(
                    "agents.duplicate",
                    f"Duplicate agent name '{agent.name}'.",
                    agent.name,
                )
            )
        seen.add(agent.name)
    if subject.entry_agent not in seen:
        issues.append(
            issue(
                "entry.unknown", f"entry_agent '{subject.entry_agent}' is not an agent."
            )
        )
    return issues


def check_tools(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    if isinstance(subject, Plan):
        extra = {p.name for p in subject.proposed_tools}
    else:
        extra = {t.name for t in subject.tools}
    known = ctx.registry_tool_names | extra
    return [
        issue(
            "tool.unknown",
            f"Agent '{a.name}' uses tool '{t}', which is not in the registry or proposals.",
            a.name,
        )
        for a in subject.agents
        for t in a.tools
        if t not in known
    ]


def placeholders(template: str) -> set[str]:
    """Root names of the `{placeholders}` in a template (`{{` is a literal brace)."""
    names = (
        field for _, field, _, _ in Formatter().parse(template) if field is not None
    )
    return {n.split(".")[0].split("[")[0] for n in names}


def check_placeholders(subject: Subject) -> list[ValidationIssue]:
    issues = []
    for agent in subject.agents:
        try:
            missing = placeholders(agent.user_prompt_template) - set(agent.inputs)
        except ValueError as error:
            issues.append(
                issue(
                    "template.syntax",
                    f"Agent '{agent.name}': invalid user_prompt_template ({error}).",
                    agent.name,
                )
            )
            continue
        if missing:
            listed = ", ".join(sorted(missing))
            issues.append(
                issue(
                    "template.placeholder",
                    f"Agent '{agent.name}' uses placeholders not listed in inputs: {listed}.",
                    agent.name,
                )
            )
    return issues


def check_topology(subject: Subject) -> list[ValidationIssue]:
    names = [a.name for a in subject.agents]
    merge, entry = subject.merge_step, subject.entry_agent
    if subject.topology is not Topology.parallel:
        if merge is not None:
            return [
                issue(
                    "topology.merge",
                    "merge_step is only allowed for the parallel topology.",
                )
            ]
        if subject.topology is Topology.pipeline and names and entry != names[0]:
            return [
                issue(
                    "topology.pipeline",
                    f"For a pipeline the entry agent must be the first agent ('{names[0]}').",
                )
            ]
        return []
    if merge is None or merge not in names:
        return [
            issue(
                "topology.merge",
                "The parallel topology needs merge_step set to an existing agent.",
            )
        ]
    if len(names) < 2 or entry == merge:
        return [
            issue(
                "topology.parallel",
                "Parallel needs at least one independent agent besides the merge step, "
                "and the entry agent must not be the merge step.",
            )
        ]
    return []


def check_agent_inputs(subject: Subject) -> list[ValidationIssue]:
    """Assumption A8: how agents other than the entry agent receive their input.

    Pipeline steps, workers and the merge agent get one text (the previous output, the
    orchestrator's task, or the joined results), so they declare exactly one input.
    Independent parallel agents get the entry agent's input mapping.
    """
    entry = next((a for a in subject.agents if a.name == subject.entry_agent), None)
    if entry is None:
        return []
    issues: list[ValidationIssue] = []
    for agent in subject.agents:
        if agent.name == entry.name:
            continue
        independent = (
            subject.topology is Topology.parallel and agent.name != subject.merge_step
        )
        if independent and set(agent.inputs) != set(entry.inputs):
            issues.append(
                issue(
                    "topology.inputs",
                    f"Agent '{agent.name}' runs in parallel with the entry agent and must "
                    f"declare the same inputs: {sorted(entry.inputs)}.",
                    agent.name,
                )
            )
        elif not independent and len(agent.inputs) != 1:
            issues.append(
                issue(
                    "topology.inputs",
                    f"Agent '{agent.name}' receives one text from another agent, so it "
                    "must declare exactly one input.",
                    agent.name,
                )
            )
    return issues


def check_eval_cases(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if len(subject.eval_cases) < ctx.eval_min_cases:
        issues.append(
            issue(
                "eval.count",
                f"At least {ctx.eval_min_cases} eval cases are required; "
                f"found {len(subject.eval_cases)}.",
            )
        )
    entry = next((a for a in subject.agents if a.name == subject.entry_agent), None)
    if entry is None:
        return issues
    for case in subject.eval_cases:
        if set(case.input) != set(entry.inputs):
            issues.append(
                issue(
                    "eval.inputs",
                    f"Eval case '{case.name}' input keys {sorted(case.input)} must equal "
                    f"the entry agent's inputs {sorted(entry.inputs)}.",
                )
            )
    return issues


def check_framework(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    framework = subject.framework
    if framework is None or ctx.supported_providers is None:
        return []
    return [
        issue(
            "framework.provider",
            f"Agent '{a.name}' uses provider '{a.model.provider.value}', "
            f"which the '{framework.value}' template does not support.",
            a.name,
        )
        for a in subject.agents
        if a.model.provider not in ctx.supported_providers
    ]


def validate(subject: Subject, ctx: ValidationContext) -> list[ValidationIssue]:
    """All issues. A plan or spec is valid iff none has severity 'error'."""
    issues = check_agents_and_entry(subject)
    if not subject.agents:
        return issues
    for found in (
        check_models(subject, ctx),
        check_effort(subject, ctx),
        check_tools(subject, ctx),
        check_placeholders(subject),
        check_topology(subject),
        check_agent_inputs(subject),
        check_eval_cases(subject, ctx),
        check_framework(subject, ctx),
    ):
        issues += found
    return issues


def has_errors(issues: list[ValidationIssue]) -> bool:
    return any(i.severity is Severity.error for i in issues)
