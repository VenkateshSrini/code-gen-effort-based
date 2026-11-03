"""The Gradio UI: layout and wiring only. All logic is in `ui_handlers`, which calls services."""

from collections.abc import Awaitable, Callable
from typing import Any

import gradio as gr

from adaptive_planner.schemas import Effort, Framework
from adaptive_planner.service_set import Services, default_services
from adaptive_planner.settings import Settings
from adaptive_planner.ui_actions import ActionHandlers
from adaptive_planner.ui_handlers import PlanHandlers
from adaptive_planner.ui_session import Session, UiError, Updates, guarded
from adaptive_planner.ui_views import AGENT_HEADERS, CHECK_HEADERS, effort_help

FRAMEWORK_CHOICES = [
    ("Microsoft Agent Framework", Framework.maf.value),
    ("AWS Strands Agents", Framework.strands.value),
]
Comps = dict[str, Any]
Handler = Callable[..., Awaitable[tuple[Session, Updates]]]


def _inputs(c: Comps, settings: Settings, svc: Services) -> None:
    gr.Markdown("## 1. Describe the job")
    providers = [s.provider.value for s in svc.get_provider_status(settings)]
    c["name_in"] = gr.Textbox(label="Project name")
    c["prompt_in"] = gr.Textbox(
        label="System prompt: what should the agents do?", lines=6
    )
    c["providers_in"] = gr.CheckboxGroup(
        providers,
        value=[p.value for p in settings.default_providers],
        label="Providers",
    )
    c["effort_in"] = gr.Radio(
        [e.value for e in Effort], value=settings.default_effort.value, label="Effort"
    )
    gr.Markdown(effort_help())
    c["create_btn"] = gr.Button("Create plan", variant="primary")
    c["spec_upload"] = gr.File(
        label="Or upload a spec file (YAML or JSON) to skip planning", type="filepath"
    )
    c["upload_btn"] = gr.Button("Generate from the uploaded spec")
    c["status"] = gr.Markdown()
    with gr.Accordion("Model discovery report", open=False):
        c["discovery"] = gr.Markdown()


def _plan_view(c: Comps) -> None:
    gr.Markdown("## 2. Review and edit the plan")
    c["topology"] = gr.Markdown()
    c["agents"] = gr.Dataframe(headers=AGENT_HEADERS, interactive=False, label="Agents")
    c["cost"] = gr.Markdown()
    c["agent_select"] = gr.Dropdown(label="Agent to edit")
    c["system_prompt"] = gr.Textbox(label="System prompt", lines=5)
    c["user_template"] = gr.Textbox(label="User prompt template", lines=3)
    c["model"] = gr.Dropdown(label="Model (only editable for medium effort)")
    with gr.Row():
        c["calls"] = gr.Number(label="Calls per run (estimate)", precision=0)
        c["tokens_in"] = gr.Number(
            label="Input tokens per call (estimate)", precision=0
        )
        c["tokens_out"] = gr.Number(
            label="Output tokens per call (estimate)", precision=0
        )
    c["proposed"] = gr.CheckboxGroup(
        label="Proposed new tools: tick to approve (a stub is generated)"
    )
    c["eval_cases"] = gr.Code(label="Evaluation cases (YAML)", language="yaml")
    c["apply_btn"] = gr.Button("Apply edits")
    c["issues"] = gr.Markdown()
    c["feedback_in"] = gr.Textbox(label="Feedback for a new plan")
    with gr.Row():
        c["replan_btn"] = gr.Button("Re-plan with feedback")
        c["reject_btn"] = gr.Button("Reject")


def _generation(c: Comps) -> None:
    gr.Markdown("## 3. Generate the project")
    c["framework_in"] = gr.Radio(
        FRAMEWORK_CHOICES, value=None, label="Which framework should the project use?"
    )
    c["generate_btn"] = gr.Button("Generate", variant="primary")
    c["gen_path"] = gr.Markdown()
    c["gen_spec"] = gr.Code(label="Spec file", language="yaml")
    c["gen_file"] = gr.File(label="Download the spec file")
    c["gen_checks"] = gr.Dataframe(
        headers=CHECK_HEADERS, interactive=False, label="Generation checks"
    )
    c["gen_commands"] = gr.Textbox(label="Commands to run it", lines=5)


def _publish_run(c: Comps) -> None:
    gr.Markdown("## 4. Publish, run, evaluate")
    c["repo_name"] = gr.Textbox(
        label="Repository that will be created", interactive=False
    )
    c["publish_confirm"] = gr.Checkbox(
        label="I confirm: create this repository and push the project"
    )
    c["publish_btn"] = gr.Button("Publish to GitHub")
    c["publish_result"] = gr.Markdown()
    c["run_input"] = gr.Textbox(label="Input for a run")
    c["estimate_run_btn"] = gr.Button("Estimate the cost of a run")
    c["run_cost"] = gr.Markdown()
    c["run_confirm"] = gr.Checkbox(label="I confirm the estimated cost")
    c["run_btn"] = gr.Button("Run")
    c["run_output"] = gr.Textbox(label="Output", lines=6)
    c["run_files"] = gr.File(label="Output and traces", file_count="multiple")
    c["estimate_eval_btn"] = gr.Button("Estimate the cost of an evaluation")
    c["eval_cost"] = gr.Markdown()
    c["eval_confirm"] = gr.Checkbox(label="I confirm the estimated cost")
    c["eval_btn"] = gr.Button("Evaluate")
    c["eval_result"] = gr.Markdown()
    c["eval_files"] = gr.File(
        label="Evaluation results and OTEL traces", file_count="multiple"
    )


# Components a handler may update (everything it can return a key for).
OUTPUT_KEYS = [
    "status", "discovery", "topology", "agents", "cost", "agent_select", "system_prompt",
    "user_template", "model", "calls", "tokens_in", "tokens_out", "proposed", "eval_cases",
    "issues", "generate_btn", "gen_path", "gen_spec", "gen_file", "gen_checks", "gen_commands",
    "repo_name", "publish_result", "run_cost", "run_output", "run_files", "eval_cost",
    "eval_result", "eval_files",
]  # fmt: skip


def _update(value: Any) -> Any:  # a form value or a property dict
    return gr.update(**value) if isinstance(value, dict) else value


def adapt(handler: Handler) -> Callable[..., Awaitable[list[Any]]]:
    """Run a handler; fill the session and every component it returned a value for."""
    safe = guarded(handler)

    async def run(*args: Any) -> list[Any]:
        try:
            session, updates = await safe(*args)
        except UiError as error:
            raise gr.Error(str(error), print_exception=False) from None
        return [
            session,
            *(_update(updates[k]) if k in updates else gr.skip() for k in OUTPUT_KEYS),
        ]

    return run


Binder = Callable[[str, Handler, list[str]], None]


def _binder(c: Comps, state: gr.State) -> Binder:
    outputs = [state, *(c[k] for k in OUTPUT_KEYS)]

    def on(button: str, handler: Handler, inputs: list[str]) -> None:
        c[button].click(adapt(handler), [state, *(c[k] for k in inputs)], outputs)

    return on


def _wire_plan(c: Comps, h: PlanHandlers, state: gr.State, on: Binder) -> None:
    async def edit(
        session: Session, name: str, prompt: str, template: str, model: str,
        calls: float, tin: float, tout: float, approved: list[str], cases: str,
    ) -> tuple[Session, Updates]:  # fmt: skip
        values = {
            "system_prompt": prompt, "user_template": template, "model": model,
            "calls": calls, "tokens_in": tin, "tokens_out": tout,
        }  # fmt: skip
        return await h.apply_edit(session, name, values, approved, cases)

    on("create_btn", h.create, ["name_in", "prompt_in", "providers_in", "effort_in"])
    on("replan_btn", h.replan, ["feedback_in"])
    on("reject_btn", h.reject, [])
    fields = ["agent_select", "system_prompt", "user_template", "model", "calls"]
    on(
        "apply_btn",
        edit,
        [*fields, "tokens_in", "tokens_out", "proposed", "eval_cases"],
    )
    outputs = [state, *(c[k] for k in OUTPUT_KEYS)]
    c["agent_select"].input(adapt(h.select_agent), [state, c["agent_select"]], outputs)


def _wire_actions(a: ActionHandlers, on: Binder) -> None:
    on("generate_btn", a.generate, ["framework_in", "proposed"])
    on("upload_btn", a.upload_spec, ["spec_upload"])
    on("publish_btn", a.publish, ["publish_confirm"])
    on("estimate_run_btn", a.estimate_run, [])
    on("run_btn", a.run, ["run_input", "run_confirm"])
    on("estimate_eval_btn", a.estimate_eval, [])
    on("eval_btn", a.evaluate, ["eval_confirm"])


def build_ui(settings: Settings, services: Services | None = None) -> gr.Blocks:
    svc = services or default_services()
    comps: Comps = {}
    with gr.Blocks(title="Adaptive Multi-Agent Planner") as demo:
        gr.Markdown("# Adaptive Multi-Agent Planner")
        state = gr.State(Session())
        _inputs(comps, settings, svc)
        _plan_view(comps)
        _generation(comps)
        _publish_run(comps)
        on = _binder(comps, state)
        _wire_plan(comps, PlanHandlers(settings, svc), state, on)
        _wire_actions(ActionHandlers(settings, svc), on)
    blocks: gr.Blocks = demo
    return blocks
