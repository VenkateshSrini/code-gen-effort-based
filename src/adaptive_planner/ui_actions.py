"""UI logic for generating, publishing, running and evaluating. No Gradio."""

from dataclasses import replace
from pathlib import Path

from adaptive_planner.results import GenerationResult
from adaptive_planner.schemas import (
    Framework,
    Plan,
)
from adaptive_planner.service_set import Services
from adaptive_planner.settings import Settings
from adaptive_planner.ui_session import Session, UiError, Updates, need_plan
from adaptive_planner.ui_views import (
    check_rows,
    cost_text,
)


class ActionHandlers:
    def __init__(self, settings: Settings, svc: Services) -> None:
        self.settings, self.svc = settings, svc

    async def _generated(
        self, session: Session, result: GenerationResult, plan: Plan | None
    ) -> tuple[Session, Updates]:
        spec_text = Path(result.spec_file).read_text(encoding="utf-8")
        repo = (
            self.svc.preview_repo_name(self.settings, plan.project_name) if plan else ""
        )
        updates: Updates = {
            "gen_path": f"Project written to `{result.project_dir}`",
            "gen_spec": spec_text,
            "gen_file": result.spec_file,
            "gen_checks": check_rows(result),
            "gen_commands": "\n".join(result.commands),
            "repo_name": repo or "Publishing needs a plan; use the commands above.",
        }
        return replace(session, generated=True, repo_name=repo), updates

    async def generate(
        self, session: Session, framework: str | None, approved: list[str]
    ) -> tuple[Session, Updates]:
        plan = need_plan(session)
        if not framework:
            raise UiError("Choose a framework first.")
        result = await self.svc.generate_project(
            self.settings, plan.plan_id, Framework(framework), approved
        )
        return await self._generated(session, result, plan)

    async def upload_spec(
        self, session: Session, path: str | None
    ) -> tuple[Session, Updates]:
        if not path:
            raise UiError("Choose a spec file (YAML or JSON) first.")
        text = Path(path).read_text(encoding="utf-8")
        result = await self.svc.generate_from_spec(self.settings, text, Path(path).name)
        return await self._generated(session, result, None)

    async def publish(
        self, session: Session, confirmed: bool
    ) -> tuple[Session, Updates]:
        plan = need_plan(session)
        if not (confirmed and session.repo_name):
            raise UiError(
                "Tick the confirmation for the repository name shown above first."
            )
        result = await self.svc.publish_project(
            self.settings, plan.plan_id, session.repo_name
        )
        return session, {
            "publish_result": f"Published: {result.repo_url} ({result.visibility})"
        }

    async def estimate_run(self, session: Session) -> tuple[Session, Updates]:
        report = await self.svc.plan_cost(self.settings, need_plan(session).plan_id)
        return session, {"run_cost": cost_text(report, "One run will cost about")}

    async def run(
        self, session: Session, text: str, confirmed: bool
    ) -> tuple[Session, Updates]:
        plan = need_plan(session)
        if not confirmed:
            raise UiError(
                "Estimate the cost and tick the confirmation first: a run makes paid model calls."
            )
        result = await self.svc.run_project(self.settings, plan.plan_id, text)
        files = [result.output_file, *([result.otel_file] if result.otel_file else [])]
        return session, {"run_output": result.output, "run_files": files}

    async def estimate_eval(self, session: Session) -> tuple[Session, Updates]:
        report = await self.svc.plan_eval_cost(
            self.settings, need_plan(session).plan_id
        )
        return session, {
            "eval_cost": cost_text(report, "An evaluation will cost about")
        }

    async def evaluate(
        self, session: Session, confirmed: bool
    ) -> tuple[Session, Updates]:
        plan = need_plan(session)
        if not confirmed:
            raise UiError(
                "Estimate the cost and tick the confirmation first: an evaluation makes paid model calls."
            )
        result = await self.svc.run_evaluation(self.settings, plan.plan_id)
        verdict = "passed" if result.passed else "below the threshold"
        summary = f"Pass rate {result.pass_rate:.0%} (threshold {result.threshold:.0%}): {verdict}."
        return session, {
            "eval_result": summary,
            "eval_files": [result.evaluation_file, result.otel_file],
        }
