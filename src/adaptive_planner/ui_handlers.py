"""UI logic for planning: create, re-plan, edit. No Gradio; every handler calls a service."""

from dataclasses import replace
from typing import Any

import yaml

from adaptive_planner.schemas import (
    AgentSpec,
    Effort,
    EvalCase,
    ModelRef,
    Plan,
    PlanRequest,
    Provider,
)
from adaptive_planner.service_set import Services
from adaptive_planner.settings import Settings
from adaptive_planner.ui_session import Session, Updates, need_plan
from adaptive_planner.ui_views import (
    agent_rows,
    cost_text,
    discovery_text,
    has_error,
    issues_text,
    model_choices,
    topology_text,
)


def _agent(plan: Plan, name: str) -> AgentSpec:
    return next(a for a in plan.agents if a.name == name)


class PlanHandlers:
    def __init__(self, settings: Settings, svc: Services) -> None:
        self.settings, self.svc = settings, svc

    async def _show_plan(self, session: Session, plan: Plan) -> Updates:
        report = await self.svc.plan_cost(self.settings, plan.plan_id)
        first = plan.agents[0]
        fields = self._agent_fields(plan, first.name)
        return {
            "topology": topology_text(plan),
            "agents": agent_rows(plan, report),
            "agent_select": {
                "choices": [a.name for a in plan.agents],
                "value": first.name,
            },
            **fields,
            "model": {
                "choices": session.models,
                "value": fields["model"],
                "interactive": plan.effort is Effort.medium,
            },
            "cost": cost_text(report, "Cost of one run"),
            "proposed": {
                "choices": [p.name for p in plan.proposed_tools],
                "value": [p.name for p in plan.proposed_tools if p.approved],
            },
            "eval_cases": yaml.safe_dump(
                [c.model_dump(mode="json") for c in plan.eval_cases], sort_keys=False
            ),
            "generate_btn": {"interactive": not session.errors},
            "status": f"Plan `{plan.plan_id}` for **{plan.project_name}** is ready.",
        }

    def _agent_fields(self, plan: Plan, name: str) -> Updates:
        agent = _agent(plan, name)
        return {
            "system_prompt": agent.system_prompt,
            "user_template": agent.user_prompt_template,
            "model": f"{agent.model.provider.value}/{agent.model.id}",
            "calls": agent.estimate.calls_per_run,
            "tokens_in": agent.estimate.input_tokens_per_call,
            "tokens_out": agent.estimate.output_tokens_per_call,
        }

    async def _adopt(self, session: Session, plan: Plan) -> tuple[Session, Updates]:
        providers = list(plan.providers)
        found = await self.svc.discover_models(self.settings, providers, ())
        session = replace(
            session, plan=plan, draft=plan, errors=False, models=model_choices(found)
        )
        updates = await self._show_plan(session, plan)
        return session, {
            **updates,
            "discovery": discovery_text(found),
            "issues": issues_text([]),
        }

    async def create(
        self,
        session: Session,
        name: str,
        prompt: str,
        providers: list[str],
        effort: str,
    ) -> tuple[Session, Updates]:
        request = PlanRequest(
            project_name=name,
            system_prompt=prompt,
            providers=[Provider(p) for p in providers],
            effort=Effort(effort),
        )
        return await self._adopt(
            session, await self.svc.create_plan(self.settings, request)
        )

    async def replan(self, session: Session, feedback: str) -> tuple[Session, Updates]:
        plan = need_plan(session)
        return await self._adopt(
            session, await self.svc.replan(self.settings, plan.plan_id, feedback)
        )

    async def select_agent(
        self, session: Session, name: str
    ) -> tuple[Session, Updates]:
        return session, self._agent_fields(session.draft or need_plan(session), name)

    def _edited(
        self,
        plan: Plan,
        name: str,
        values: dict[str, Any],
        approved: list[str],
        cases_yaml: str,
    ) -> Plan:
        provider, _, model_id = str(values["model"]).partition("/")
        changes: dict[str, Any] = {
            "system_prompt": values["system_prompt"],
            "user_prompt_template": values["user_template"],
            "estimate": _agent(plan, name).estimate.model_copy(
                update={
                    "calls_per_run": int(values["calls"]),
                    "input_tokens_per_call": int(values["tokens_in"]),
                    "output_tokens_per_call": int(values["tokens_out"]),
                }
            ),
        }
        if (
            plan.effort is Effort.medium and model_id
        ):  # low/high models are assigned by code
            changes["model"] = ModelRef(provider=Provider(provider), id=model_id)
        agents = [
            a.model_copy(update=changes) if a.name == name else a for a in plan.agents
        ]
        tools = [
            t.model_copy(update={"approved": t.name in approved})
            for t in plan.proposed_tools
        ]
        cases = [EvalCase.model_validate(c) for c in yaml.safe_load(cases_yaml) or []]
        return plan.model_copy(
            update={"agents": agents, "proposed_tools": tools, "eval_cases": cases}
        )

    async def apply_edit(
        self,
        session: Session,
        name: str,
        values: dict[str, Any],
        approved: list[str],
        cases_yaml: str,
    ) -> tuple[Session, Updates]:
        draft = self._edited(
            session.draft or need_plan(session),
            name,
            values,
            approved,
            cases_yaml,
        )
        issues = await self.svc.update_plan(self.settings, draft)
        errors = has_error(issues)
        session = replace(
            session, draft=draft, errors=errors, plan=session.plan if errors else draft
        )
        updates: Updates = {
            "issues": issues_text(issues),
            "generate_btn": {"interactive": not errors},
        }
        if not errors:
            updates |= await self._show_plan(session, draft)
        return session, updates

    async def reject(self, session: Session) -> tuple[Session, Updates]:
        return Session(), {
            "status": "Plan rejected. Start again from the inputs above."
        }
