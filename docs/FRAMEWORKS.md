# Frameworks: the two templates

## Contents
1. [What each template contains](#what-each-template-contains)
2. [Topology mapping](#topology-mapping)
3. [Supported providers](#supported-providers)
4. [Known differences](#known-differences)
5. [How a template is written, verified and updated](#how-a-template-is-written-verified-and-updated)

## What each template contains

`templates/maf/` (Microsoft Agent Framework) and `templates/strands/` (AWS Strands Agents) have the same layout
and the same binding functions; only the framework code differs:

```
README.md  pyproject.toml  uv.lock  .python-version  .gitignore  .env.example  template.yaml
src/agent_project/  settings, spec_model, tool_loader, providers, agents, telemetry, evaluation,
                    reports, errors, redaction, cli
tools/              (empty; the app adds a stub per approved new tool)
run.py  eval.py     thin command line scripts
tests/              fast tests with fake models
```

`template.yaml` is the manifest. Only `verify-template --write-manifest` writes it, and the app refuses a template
without one. A template is spec-agnostic: it has no prompt, agent name, model id, price or URL in its code, and it
never relies on a framework default model: every agent gets an explicit model from `providers.make_model`.

In the Microsoft Agent Framework template every agent is a plain `agent_framework.Agent`; only the chat client
differs by provider. In the Strands template every agent is a plain `strands.Agent` created with an explicit model
(Strands would otherwise default to Amazon Bedrock; a contract test checks this).

## Topology mapping

Both templates implement the topologies with plain asynchronous code (no framework graph or workflow
primitive), so the input rules (assumption A8, see [SPEC_FORMAT.md](SPEC_FORMAT.md)) mean exactly the same thing.

| Topology | Microsoft Agent Framework | Strands |
|---|---|---|
| `pipeline` | Agents run in spec order; each output becomes the next agent's single input | Same |
| `orchestrator_worker` | Each worker is exposed to the orchestrator as a `FunctionTool` with the spec's schema | Each worker is exposed as a `strands.tool` whose function signature names the worker's input (Strands checks calls against the signature) |
| `parallel` | Independent agents run with `asyncio.gather`, then the merge agent gets the joined results | Same |

A one-agent spec just runs that agent. A run is capped at `AGENT_MAX_REQUESTS` model requests (a chat middleware in
MAF, a `BeforeModelCallEvent` hook in Strands) and each call at `REQUEST_TIMEOUT_SECONDS`. If a worker fails, the
run fails after the orchestrator returns (both frameworks would otherwise hand the error to the model).

## Supported providers

The manifest of each template lists what was verified to build offline with fake credentials.

| Provider | Microsoft Agent Framework | Strands |
|---|---|---|
| `openai` | yes (`OpenAIChatClient`) | yes (`OpenAIModel`) |
| `anthropic` | yes (`AnthropicClient`) | yes (`AnthropicModel`; needs a token limit, see below) |
| `bedrock` | yes (`BedrockChatClient`) | yes (`BedrockModel`) |
| `foundry` | yes (`FoundryChatClient` with Azure identity) | **no**: Strands has no Foundry model class |
| `vertex` | yes (`GeminiChatClient` on Vertex AI) | yes (`GeminiModel` on a Vertex AI client) |

A plan that uses a provider the chosen framework does not support is refused at generation with a message naming the
agent, provider and framework. No provider was verified against the live service (no credentials were available).

Strands' Anthropic model requires `max_tokens`. An agent's `max_output_tokens` is used; if it is empty,
`DEFAULT_MAX_OUTPUT_TOKENS` is used; if neither is set the template fails with a clear message. The Microsoft Agent
Framework template applies the same default but does not require it.

## Known differences

| Topic | Microsoft Agent Framework | Strands |
|---|---|---|
| Evaluation | Local evaluators of the core package. There is no built-in LLM judge, so the template's judge check calls the judge model with the case's rubric as its instructions | `strands-agents-evals`: `OutputEvaluator` (explicit judge model) and `ToolCalled` |
| Scores | The framework scores a check as pass or fail (1.0 or 0.0); the judge's own 0..1 score is reported as the `output_rubric` score | Float scores |
| Content in traces | Switch: `OTEL_CAPTURE_CONTENT` maps to the framework's sensitive-data flag | No switch exists: the template removes content events and attributes itself |
| Case tag on spans | A span processor sets `eval.case` | Agents are built with `trace_attributes` so every span carries `eval.case` |
| Tool errors | Handed back to the model by the framework; the template re-raises the first worker error afterwards | Same |

## How a template is written, verified and updated

A template is written by hand (no model writes code) following the contract (`uv run python -c "from
adaptive_planner.contract import render_contract; print(render_contract())"`). It must pass:

```
uv run verify-template --framework maf
uv run verify-template --framework strands
```

The check runs every step and reports all failures at once: allowed files and dependencies, no other package
manager, size limits, no forbidden literals or spec content in code, `.gitignore` and `.env.example` rules,
`uv lock --check`, `uv sync --locked`, compile, ruff, mypy strict, import resolution, a spec JSON Schema identical to
`contract_tests/spec.schema.json`, no duplicated code, the contract tests in `contract_tests/<framework>/` and the
template's own tests. Add `--write-manifest` to write `template.yaml` after a fully passing run. Redo the whole
verification when a framework, its dependencies or `spec_version` change, and never commit a failing template.
