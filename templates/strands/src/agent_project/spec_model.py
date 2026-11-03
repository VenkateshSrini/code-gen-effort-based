"""The spec file models (the same shape as the host's `spec.schema.json`) and the loader."""

import json
from enum import StrEnum
from pathlib import Path
from string import Formatter
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from agent_project.errors import ConfigError

PosInt = Annotated[int, Field(gt=0, strict=True)]


SnakeName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", strict=True)]


class Provider(StrEnum):
    anthropic = "anthropic"
    openai = "openai"
    bedrock = "bedrock"
    foundry = "foundry"
    vertex = "vertex"


class Effort(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


class Topology(StrEnum):
    pipeline = "pipeline"
    orchestrator_worker = "orchestrator_worker"
    parallel = "parallel"


class Complexity(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class Framework(StrEnum):
    maf = "maf"
    strands = "strands"


class EvalKind(StrEnum):
    output_rubric = "output_rubric"
    tool_trajectory = "tool_trajectory"


class Strict(BaseModel):
    """Base for every model: unknown keys are errors."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class ToolSpec(Strict):
    name: SnakeName
    description: StrictStr
    input_schema: dict[str, Any]  # JSON Schema: free-form by definition
    implementation: StrictStr | None = None  # "package.module:function" or None => stub


class Estimate(Strict):
    calls_per_run: PosInt
    input_tokens_per_call: PosInt
    output_tokens_per_call: PosInt


class ModelRef(Strict):
    provider: Provider
    id: StrictStr


class AgentSpec(Strict):
    name: SnakeName
    role: StrictStr
    system_prompt: StrictStr
    user_prompt_template: StrictStr
    inputs: list[StrictStr]
    tools: list[StrictStr]
    complexity: Complexity
    model: ModelRef
    model_rationale: StrictStr
    upgrade_justification: StrictStr | None = None
    estimate: Estimate
    temperature: float | None = None
    max_output_tokens: PosInt | None = None


class EvalCase(Strict):
    name: StrictStr
    input: dict[str, str]
    expected_output: StrictStr | None = None
    rubric: StrictStr | None = None
    expected_tools: list[StrictStr] = Field(default_factory=list)
    kinds: list[EvalKind]


class ProjectSpec(Strict):
    """Content of the spec file. Built from a Plan by `spec.build_spec`."""

    spec_version: StrictInt
    project_name: StrictStr
    framework: Framework
    providers: list[Provider]
    effort: Effort
    topology: Topology
    topology_justification: StrictStr
    entry_agent: StrictStr
    merge_step: StrictStr | None
    tools: list[ToolSpec]
    agents: Annotated[list[AgentSpec], Field(min_length=1)]
    eval_cases: list[EvalCase]


SUPPORTED_SPEC_VERSION = 1
JSON_SUFFIX = ".json"


def placeholders(template: str) -> set[str]:
    """Root names of the `{placeholders}` in a template (`{{` is a literal brace)."""
    names = (f for _, f, _, _ in Formatter().parse(template) if f is not None)
    return {n.split(".")[0].split("[")[0] for n in names}


def _check_agents(spec: ProjectSpec) -> list[str]:
    problems: list[str] = []
    names = [a.name for a in spec.agents]
    problems += [
        f"agents: duplicate agent name '{n}'" for n in sorted(set(names)) if names.count(n) > 1
    ]
    if spec.entry_agent not in names:
        problems.append(f"entry_agent: '{spec.entry_agent}' is not an agent")
    tool_names = {t.name for t in spec.tools}
    for agent in spec.agents:
        try:
            missing = placeholders(agent.user_prompt_template) - set(agent.inputs)
        except ValueError as error:
            problems.append(f"agents.{agent.name}.user_prompt_template: invalid template ({error})")
            continue
        if missing:
            problems.append(
                f"agents.{agent.name}.inputs: undeclared placeholders {sorted(missing)}"
            )
        problems += [
            f"agents.{agent.name}.tools: unknown tool '{t}'"
            for t in agent.tools
            if t not in tool_names
        ]
    return problems


def _check_topology(spec: ProjectSpec) -> list[str]:
    names = [a.name for a in spec.agents]
    merge, entry = spec.merge_step, spec.entry_agent
    if spec.topology is not Topology.parallel:
        if merge is not None:
            return ["merge_step: only allowed for the parallel topology"]
        if spec.topology is Topology.pipeline and entry != names[0]:
            return [f"entry_agent: a pipeline starts with its first agent '{names[0]}'"]
        return []
    if merge is None or merge not in names:
        return ["merge_step: the parallel topology needs an existing agent here"]
    if len(names) < 2 or entry == merge:
        return ["topology: parallel needs an independent entry agent besides the merge step"]
    return []


def _check_inputs(spec: ProjectSpec) -> list[str]:
    """Agents other than the entry agent receive one text, or the entry agent's inputs."""
    entry = next((a for a in spec.agents if a.name == spec.entry_agent), None)
    if entry is None:
        return []
    problems = []
    for agent in spec.agents:
        independent = spec.topology is Topology.parallel and agent.name != spec.merge_step
        if agent.name == entry.name:
            continue
        if independent and set(agent.inputs) != set(entry.inputs):
            problems.append(f"agents.{agent.name}.inputs: must equal the entry agent's inputs")
        elif not independent and len(agent.inputs) != 1:
            problems.append(f"agents.{agent.name}.inputs: must declare exactly one input")
    return problems


def check_spec(spec: ProjectSpec) -> list[str]:
    """Problems that would make the spec unsafe or impossible to run."""
    problems = _check_agents(spec)
    if not problems:
        problems = _check_topology(spec) + _check_inputs(spec)
    return problems


def _field_errors(error: ValidationError, source: str) -> str:
    lines = []
    for item in error.errors(include_input=False, include_url=False):
        path = ".".join(str(p) for p in item["loc"]) or "(root)"
        lines.append(f"{source}: {path}: {item['msg']}")
    return "\n".join(lines)


def parse_spec(text: str, source: str, as_json: bool) -> ProjectSpec:
    """Parse spec text (safe YAML, or JSON). Raises one ConfigError naming the field path."""
    try:
        data: Any = json.loads(text) if as_json else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise ConfigError(
            f"{source}: not valid {'JSON' if as_json else 'YAML'} ({error})."
        ) from None
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: the spec must be a mapping of fields.")
    version = data.get("spec_version")
    if (
        isinstance(version, int)
        and not isinstance(version, bool)
        and version != SUPPORTED_SPEC_VERSION
    ):
        raise ConfigError(
            f"{source}: unsupported spec_version {version}; "
            f"this template supports {SUPPORTED_SPEC_VERSION}."
        )
    try:
        spec = ProjectSpec.model_validate(data)
    except ValidationError as error:
        raise ConfigError(_field_errors(error, source)) from None
    problems = check_spec(spec)
    if problems:
        raise ConfigError("\n".join(f"{source}: {p}" for p in problems))
    return spec


def load_spec(path: Path) -> ProjectSpec:
    """`.json` is read with the json module, any other extension as safe YAML."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{path}: cannot read the spec ({error}).") from None
    return parse_spec(text, str(path), path.suffix.lower() == JSON_SUFFIX)
