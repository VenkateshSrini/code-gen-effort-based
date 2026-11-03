"""All shared Pydantic models and enums. Each concept is defined once, here."""

from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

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


class ModelInfo(Strict):
    provider: Provider
    id: StrictStr
    tier: StrictStr
    rank: StrictInt
    context_window: StrictInt | None
    max_output_tokens: StrictInt | None
    input_price_per_mtok: float | None
    output_price_per_mtok: float | None
    currency: StrictStr
    enabled: StrictBool
    notes: StrictStr | None = None


class ToolSpec(Strict):
    name: SnakeName
    description: StrictStr
    input_schema: dict[str, Any]  # JSON Schema: free-form by definition
    implementation: StrictStr | None = None  # "package.module:function" or None => stub


class ToolProposal(Strict):
    name: SnakeName
    description: StrictStr
    input_schema: dict[str, Any]  # JSON Schema: free-form by definition
    reason: StrictStr
    approved: StrictBool = False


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


class Plan(Strict):
    plan_id: StrictStr
    project_name: StrictStr
    providers: list[Provider]
    effort: Effort
    topology: Topology
    topology_justification: StrictStr
    agents: Annotated[list[AgentSpec], Field(min_length=1)]
    entry_agent: StrictStr
    merge_step: StrictStr | None = None
    proposed_tools: list[ToolProposal] = Field(default_factory=list)
    eval_cases: list[EvalCase] = Field(default_factory=list)
    framework: Framework | None = None
    notes: StrictStr = ""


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


class Severity(StrEnum):
    error = "error"
    warning = "warning"


class ValidationIssue(Strict):
    code: StrictStr
    agent: StrictStr | None = None
    message: StrictStr
    severity: Severity = Severity.error


class PlanRequest(Strict):
    """Body of `POST /plans`."""

    project_name: StrictStr
    system_prompt: StrictStr
    providers: Annotated[list[Provider], Field(min_length=1)]
    effort: Effort
