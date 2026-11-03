"""The planner's output schema and its conversion into a `Plan`.

The draft is deliberately flat and has no free-form dicts: structured-output modes of
some providers reject open-ended objects. Facts the planner must not decide (plan id,
project name, providers, effort, framework) come from the request, not the model.
"""

import json
from typing import Annotated

from pydantic import Field, StrictStr

from adaptive_planner.schemas import (
    AgentSpec,
    Complexity,
    Estimate,
    EvalCase,
    EvalKind,
    ModelRef,
    Plan,
    PlanRequest,
    PosInt,
    Provider,
    Strict,
    ToolProposal,
    Topology,
)


class NameValue(Strict):
    name: StrictStr
    value: StrictStr


class DraftAgent(Strict):
    name: StrictStr
    role: StrictStr
    system_prompt: StrictStr
    user_prompt_template: StrictStr
    inputs: list[StrictStr]
    tools: list[StrictStr]
    complexity: Complexity
    provider: Provider
    model_id: StrictStr
    model_rationale: StrictStr
    upgrade_justification: StrictStr | None
    calls_per_run: PosInt
    input_tokens_per_call: PosInt
    output_tokens_per_call: PosInt


class DraftEvalCase(Strict):
    name: StrictStr
    input: list[NameValue]  # one entry per entry-agent input placeholder
    expected_output: StrictStr | None
    rubric: StrictStr | None
    expected_tools: list[StrictStr]
    kinds: list[EvalKind]


class DraftToolProposal(Strict):
    name: StrictStr
    description: StrictStr
    input_schema_json: StrictStr  # a JSON Schema object, serialized
    reason: StrictStr


class PlanDraft(Strict):
    topology: Topology
    topology_justification: StrictStr
    agents: Annotated[list[DraftAgent], Field(min_length=1)]
    entry_agent: StrictStr
    merge_step: StrictStr | None
    proposed_tools: list[DraftToolProposal]
    eval_cases: list[DraftEvalCase]
    notes: StrictStr


def _agent(draft: DraftAgent) -> AgentSpec:
    return AgentSpec(
        name=draft.name,
        role=draft.role,
        system_prompt=draft.system_prompt,
        user_prompt_template=draft.user_prompt_template,
        inputs=draft.inputs,
        tools=draft.tools,
        complexity=draft.complexity,
        model=ModelRef(provider=draft.provider, id=draft.model_id),
        model_rationale=draft.model_rationale,
        upgrade_justification=draft.upgrade_justification,
        estimate=Estimate(
            calls_per_run=draft.calls_per_run,
            input_tokens_per_call=draft.input_tokens_per_call,
            output_tokens_per_call=draft.output_tokens_per_call,
        ),
    )


def _proposal(draft: DraftToolProposal) -> ToolProposal:
    return ToolProposal(
        name=draft.name,
        description=draft.description,
        input_schema=json.loads(draft.input_schema_json),
        reason=draft.reason,
    )


def _case(draft: DraftEvalCase) -> EvalCase:
    return EvalCase(
        name=draft.name,
        input={pair.name: pair.value for pair in draft.input},
        expected_output=draft.expected_output,
        rubric=draft.rubric,
        expected_tools=draft.expected_tools,
        kinds=draft.kinds,
    )


def plan_from_draft(draft: PlanDraft, request: PlanRequest, plan_id: str) -> Plan:
    """Raises pydantic.ValidationError or ValueError (bad JSON Schema text) on bad drafts."""
    return Plan(
        plan_id=plan_id,
        project_name=request.project_name,
        providers=request.providers,
        effort=request.effort,
        topology=draft.topology,
        topology_justification=draft.topology_justification,
        agents=[_agent(a) for a in draft.agents],
        entry_agent=draft.entry_agent,
        merge_step=draft.merge_step,
        proposed_tools=[_proposal(t) for t in draft.proposed_tools],
        eval_cases=[_case(c) for c in draft.eval_cases],
        notes=draft.notes,
    )
