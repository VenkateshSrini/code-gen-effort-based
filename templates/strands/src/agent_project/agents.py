"""Build agents from the spec and run the topology (AWS Strands Agents).

Every agent is a plain `strands.Agent` created with an explicit model (Strands would
otherwise default to Bedrock). Topology semantics (assumption A8): the entry agent gets the
input mapping; every other pipeline step, worker and the merge agent gets ONE text;
independent parallel agents get the entry agent's mapping.
"""

import asyncio
import inspect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from strands import Agent, tool
from strands.hooks import BeforeModelCallEvent
from strands.tools.decorator import DecoratedFunctionTool

from agent_project import providers
from agent_project.errors import ConfigError, RequestLimitError
from agent_project.settings import Settings, load_settings, require_credentials
from agent_project.spec_model import AgentSpec, ProjectSpec, Topology
from agent_project.telemetry import CASE_ATTRIBUTE, current_case
from agent_project.tool_loader import Tool, resolve_tools

Values = Mapping[str, str]
ToolObject = DecoratedFunctionTool[..., Any]


class RequestBudget:
    """Counts model requests of one run and stops it at the limit (AGENT_MAX_REQUESTS)."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    def hook(self) -> Callable[[BeforeModelCallEvent], None]:
        def before_model_call(event: BeforeModelCallEvent) -> None:
            self.used += 1
            if self.used > self.limit:
                raise RequestLimitError(
                    f"The run needed more than {self.limit} model requests. "
                    "Raise AGENT_MAX_REQUESTS in .env if that is intended."
                )

        return before_model_call


@dataclass
class TopologyRun:
    output: str
    tool_calls: list[str]  # names of every tool any agent called, in order


@dataclass
class RunContext:
    spec: ProjectSpec
    timeout: float
    agents: dict[str, Agent] = field(default_factory=dict)
    tool_calls: list[str] = field(default_factory=list)
    failure: BaseException | None = None  # first error raised inside a worker tool

    def agent_spec(self, name: str) -> AgentSpec:
        return next(a for a in self.spec.agents if a.name == name)


def build_tool_objects(spec: ProjectSpec, tools: Mapping[str, Tool]) -> dict[str, ToolObject]:
    """Wrap each resolved callable with the spec's own JSON Schema (the spec is the truth)."""
    return {
        t.name: tool(name=t.name, description=t.description, inputSchema=t.input_schema)(
            tools[t.name]
        )
        for t in spec.tools
    }


def build_agent(
    spec: AgentSpec,
    settings: Settings,
    tools: Mapping[str, ToolObject],
    budget: RequestBudget | None = None,
    extra_tools: Sequence[ToolObject] = (),
) -> Agent:
    """One function builds any agent: an explicit model, the spec's prompt, tools, options."""
    model = providers.make_model(
        settings, spec.model.provider, spec.model.id, spec.temperature, spec.max_output_tokens
    )
    case = current_case()
    hooks: list[Any] | None = [budget.hook()] if budget else None
    return Agent(
        model=model,
        system_prompt=spec.system_prompt,
        tools=[*(tools[name] for name in spec.tools), *extra_tools],
        name=spec.name,
        description=spec.role,
        callback_handler=None,
        hooks=hooks,
        trace_attributes={CASE_ATTRIBUTE: case} if case else None,
    )


def render_prompt(agent: AgentSpec, values: Values) -> str:
    """Fill the user prompt template. A missing value names the agent and the key."""
    for key in agent.inputs:
        if key not in values:
            raise ConfigError(f"Agent '{agent.name}': no value for input '{key}'.")
    try:
        return agent.user_prompt_template.format_map(values)
    except (KeyError, IndexError, ValueError) as error:
        raise ConfigError(
            f"Agent '{agent.name}': cannot fill its prompt template ({error})."
        ) from None


def normalize_input(spec: ProjectSpec, user_input: str | Values) -> dict[str, str]:
    """A mapping is used as is; a plain string fills the entry agent's only input."""
    if not isinstance(user_input, str):
        return dict(user_input)
    entry = next(a for a in spec.agents if a.name == spec.entry_agent)
    if len(entry.inputs) != 1:
        raise ConfigError(
            f"Agent '{entry.name}' has inputs {entry.inputs}: give a mapping, not a plain text."
        )
    return {entry.inputs[0]: user_input}


def _limit_error(error: BaseException) -> RequestLimitError | None:
    """Strands wraps errors raised in hooks; find the original request-limit error."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if isinstance(current, RequestLimitError):
            return current
        seen.add(id(current))
        current = (
            getattr(current, "original_exception", None) or current.__cause__ or current.__context__
        )
    return None


def _text(result: Any) -> str:  # strands.agent.AgentResult
    blocks = result.message.get("content", [])
    return "".join(str(b["text"]) for b in blocks if "text" in b)


def _called_tools(agent: Agent, before: int) -> list[str]:
    return [
        str(block["toolUse"]["name"])
        for message in agent.messages[before:]
        for block in message.get("content", [])
        if "toolUse" in block
    ]


async def _ask(ctx: RunContext, name: str, values: Values) -> str:
    agent = ctx.agents[name]
    before = len(agent.messages)
    text = render_prompt(ctx.agent_spec(name), values)
    try:
        result = await asyncio.wait_for(agent.invoke_async(text), ctx.timeout)
    except Exception as error:
        limit = _limit_error(error)
        if limit is not None:
            raise limit from None
        raise
    ctx.tool_calls.extend(_called_tools(agent, before))
    return _text(result)


def _worker_tool(ctx: RunContext, worker: AgentSpec) -> ToolObject:
    """A worker exposed to the orchestrator as a tool taking its single text input."""
    key = worker.inputs[0]

    async def run_worker(**arguments: str) -> str:
        try:
            return await _ask(ctx, worker.name, {key: arguments[key]})
        except Exception as error:
            ctx.failure = ctx.failure or error  # Strands would hand the error to the model
            raise

    # Strands validates a tool call against the function's signature (not the schema we show
    # the model), so the function must really have a parameter named after the input.
    parameter = inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY, annotation=str)
    run_worker.__signature__ = inspect.Signature([parameter], return_annotation=str)  # type: ignore[attr-defined]
    run_worker.__annotations__ = {key: str, "return": str}
    schema = {"type": "object", "properties": {key: {"type": "string"}}, "required": [key]}
    return tool(name=worker.name, description=worker.role, inputSchema=schema)(run_worker)


def _build_all(
    ctx: RunContext, settings: Settings, tools: Mapping[str, ToolObject], budget: RequestBudget
) -> None:
    spec = ctx.spec
    workers = [a for a in spec.agents if a.name != spec.entry_agent]
    for agent in spec.agents:
        extra: list[ToolObject] = []
        if spec.topology is Topology.orchestrator_worker and agent.name == spec.entry_agent:
            extra = [_worker_tool(ctx, w) for w in workers]
        ctx.agents[agent.name] = build_agent(agent, settings, tools, budget, extra)


async def _pipeline(ctx: RunContext, values: Values) -> str:
    text = ""
    for index, agent in enumerate(ctx.spec.agents):
        step_values = values if index == 0 else {agent.inputs[0]: text}
        text = await _ask(ctx, agent.name, step_values)
    return text


async def _parallel(ctx: RunContext, values: Values) -> str:
    spec = ctx.spec
    independent = [a.name for a in spec.agents if a.name != spec.merge_step]
    results = await asyncio.gather(*(_ask(ctx, name, values) for name in independent))
    joined = "\n\n".join(
        f"{name}:\n{text}" for name, text in zip(independent, results, strict=True)
    )
    merge = ctx.agent_spec(spec.merge_step or "")
    return await _ask(ctx, merge.name, {merge.inputs[0]: joined})


async def run_traced(
    spec: ProjectSpec,
    user_input: str | Values,
    settings: Settings | None = None,
    tools: Mapping[str, Tool] | None = None,
) -> TopologyRun:
    """Run the topology once and keep the names of every tool called (evaluation needs them)."""
    settings = settings or load_settings()
    require_credentials(settings, {a.model.provider for a in spec.agents})
    tool_objects = build_tool_objects(spec, tools if tools is not None else resolve_tools(spec))
    ctx = RunContext(spec, settings.request_timeout_seconds)
    _build_all(ctx, settings, tool_objects, RequestBudget(settings.agent_max_requests))
    values = normalize_input(spec, user_input)
    if spec.topology is Topology.pipeline:
        output = await _pipeline(ctx, values)
    elif spec.topology is Topology.parallel:
        output = await _parallel(ctx, values)
    else:
        output = await _ask(ctx, spec.entry_agent, values)
    if ctx.failure is not None:
        raise ctx.failure
    return TopologyRun(output=output, tool_calls=ctx.tool_calls)


async def run_topology(spec: ProjectSpec, user_input: str | Values) -> str:
    return (await run_traced(spec, user_input)).output
