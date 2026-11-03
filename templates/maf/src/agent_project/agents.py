"""Build agents from the spec and run the topology.

Every agent is a plain `agent_framework.Agent`; only its client differs by provider.
Topology semantics (assumption A8): the entry agent gets the input mapping; every other
pipeline step, worker and the merge agent gets ONE text; independent parallel agents get
the entry agent's mapping.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field

from agent_framework import Agent, ChatContext, ChatMiddleware, FunctionTool, Message

from agent_project import providers
from agent_project.errors import ConfigError, RequestLimitError
from agent_project.settings import Settings, load_settings, require_credentials
from agent_project.spec_model import AgentSpec, ProjectSpec, Topology
from agent_project.tool_loader import Tool, resolve_tools

Values = Mapping[str, str]


class RequestBudget(ChatMiddleware):
    """Counts model requests of one run and stops it at the limit (AGENT_MAX_REQUESTS)."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        self.used += 1
        if self.used > self.limit:
            raise RequestLimitError(
                f"The run needed more than {self.limit} model requests. "
                "Raise AGENT_MAX_REQUESTS in .env if that is intended."
            )
        await call_next()


@dataclass
class TopologyRun:
    output: str
    messages: list[Message]  # every message of every agent, including tool calls


@dataclass
class RunContext:
    spec: ProjectSpec
    timeout: float
    agents: dict[str, Agent] = field(default_factory=dict)
    trace: list[Message] = field(default_factory=list)
    failure: BaseException | None = None  # first error raised inside a worker tool

    def agent_spec(self, name: str) -> AgentSpec:
        return next(a for a in self.spec.agents if a.name == name)


def build_tool_objects(spec: ProjectSpec, tools: Mapping[str, Tool]) -> dict[str, FunctionTool]:
    """Wrap each resolved callable with the spec's own JSON Schema (the spec is the truth)."""
    return {
        t.name: FunctionTool(
            name=t.name, description=t.description, func=tools[t.name], input_model=t.input_schema
        )
        for t in spec.tools
    }


def build_agent(
    spec: AgentSpec,
    settings: Settings,
    tools: Mapping[str, FunctionTool],
    budget: RequestBudget | None = None,
    extra_tools: Sequence[FunctionTool] = (),
) -> Agent:
    """One function builds any agent: an explicit client, the spec's prompt, tools, options."""
    client = providers.make_model(settings, spec.model.provider, spec.model.id)
    options = {
        key: value
        for key, value in (
            ("temperature", spec.temperature),
            ("max_tokens", spec.max_output_tokens or settings.default_max_output_tokens),
        )
        if value is not None
    }
    return Agent(
        client,
        spec.system_prompt,
        name=spec.name,
        description=spec.role,
        tools=[*(tools[name] for name in spec.tools), *extra_tools],
        default_options=options or None,
        middleware=[budget] if budget else None,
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


async def _ask(ctx: RunContext, name: str, values: Values) -> str:
    text = render_prompt(ctx.agent_spec(name), values)
    response = await asyncio.wait_for(ctx.agents[name].run(text), ctx.timeout)
    ctx.trace.extend(response.messages)
    return str(response.text)


def _worker_tool(ctx: RunContext, worker: AgentSpec) -> FunctionTool:
    """A worker exposed to the orchestrator as a tool taking its single text input."""
    key = worker.inputs[0]

    async def run_worker(**arguments: str) -> str:
        try:
            return await _ask(ctx, worker.name, {key: arguments[key]})
        except Exception as error:
            ctx.failure = ctx.failure or error  # MAF would hand the error to the model
            raise

    schema = {"type": "object", "properties": {key: {"type": "string"}}, "required": [key]}
    return FunctionTool(
        name=worker.name, description=worker.role, func=run_worker, input_model=schema
    )


def _build_all(
    ctx: RunContext, settings: Settings, tools: Mapping[str, FunctionTool], budget: RequestBudget
) -> None:
    spec = ctx.spec
    workers = [a for a in spec.agents if a.name != spec.entry_agent]
    for agent in spec.agents:
        extra: list[FunctionTool] = []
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
    """Run the topology once and keep every message (evaluation needs the tool calls)."""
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
    return TopologyRun(output=output, messages=ctx.trace)


async def run_topology(spec: ProjectSpec, user_input: str | Values) -> str:
    return (await run_traced(spec, user_input)).output
