# PROMPT: Adaptive Multi-Agent Planner

**Stack:** Python, uv, FastAPI, Gradio, Microsoft Agent Framework (planner), AWS Strands Agents or Microsoft Agent Framework (generated projects), Pydantic, OpenTelemetry.

This document is written for a capable but literal implementer (a coding assistant, possibly a smaller model). It tells you exactly what to build, in what order, with which rules. **Do not improvise. Do not fill gaps with guesses. Follow section 0 first.**

---

## 0. How to work (read before anything else)

1. Read this entire document once before writing code.
2. Work strictly in the order of section 23 (Build order). Finish and verify each step before starting the next.
3. After every step, run the commands for that step (section 20) and fix all errors before continuing. Never stack unverified work.
4. If something is ambiguous, missing, or this document seems to contradict itself or reality: **stop and ask ONE question** with your recommended answer, then wait. Never ask several questions at once. Never silently choose.
5. If you need a fact you do not have (an API name, a package name, a parameter, a version, a command flag): **search the web or read the installed package's docs/source** before using it. If you have no web access, introspect the installed package (`uv run python -c "import x; help(x)"`) or ask. Never guess.
6. Keep each change small. Prefer many small files under 300 lines over one large file.
7. Record every question you asked and the answer in `docs/DECISIONS.md`.
8. Section 4 lists assumptions that are NOT yet confirmed. Implement them as written, record them in `docs/DECISIONS.md` as "assumed", and mention them in your final report.
9. At the end, produce the final report in section 24. If any gate failed or was skipped, say so first.

---

## 1. Non-negotiable principles (violating any = task failed)

### 1.1 KISS, strict
- Choose the simplest design that satisfies the requirements. No speculative abstractions, no plugin systems, no metaclasses, no dependency-injection frameworks, no "future-proofing".
- Plain functions over classes when there is no state. Plain Pydantic models over class hierarchies.
- No base class with one subclass. No interface with one implementation. The only allowed multi-implementation seams are: the **provider adapters** (section 10) and the **framework adapters** (section 16.4), because the requirements demand several implementations.
- No file over ~300 lines. No function over ~40 lines (justify any exception in a comment).
- Allowed dependencies are listed in section 5. Adding another requires a one-line justification in `docs/ARCHITECTURE.md`.
- Between two designs that both work, ship the one with fewer moving parts.

### 1.2 DRY, strict
- Every fact has exactly one home: one schema per concept, one reader per env var (the `Settings` class), one parser per file format, one validator for plans, one cost function, one function that builds an agent from a spec, one function that dumps OTEL spans to JSON, one function that writes eval results.
- FastAPI routes, Gradio handlers, the CLI and the planner's tools all call the **same service functions** (section 9). No logic is written twice.
- A generated project is a **copy of a verified framework template plus a spec file** (section 16). The template is ordinary code written once per framework by you (the implementer) following section 16.3 and gated by `verify-template`. No LLM writes code at any point inside the application. The rules in this section 1 apply to template code in full; section 16.3 only adds what is specific to templates (no rule is written twice).
- Documentation states each fact once; other docs link to it.
- Tests share fixtures/factories.
- Before finishing, run the duplication check (section 20) and fix findings.

### 1.3 No hard-coding, strict
Nothing environment-specific or changeable is a literal in source code. This includes: API keys, URLs, model IDs, model names, prices, tier names and order, effort-to-tier mapping, timeouts, retry counts, ports, hosts, paths, file and directory names, GitHub owner/visibility/name format, timestamp format, timezone, log level, planner prompt text.
- These come from `.env` (typed `Settings`), the `.models` files, the policy file, the tool registry file, or the planner prompt file (all in sections 6 and 7).
- Allowed literals: field names of Pydantic models, enum values of closed sets defined in section 8, the literal env-var names inside `Settings`, HTTP route paths, and user-facing message text.
- A literal that looks like a model ID (`claude-...`, `gpt-...`, `gemini-...`, `amazon.`, etc.) in `src/` is a bug. In tests use obviously fake IDs like `fake-small-1`.
- Secrets are read only from `.env` or the process environment. Never log, print, return from the API, render in the UI, write into generated files, or put into git. `.env` is git-ignored; `.env.example` is committed with empty values.

### 1.4 The code must compile and run without errors, strict
- All shipped code (the main app and every generated project) must pass the gates in section 20 with zero errors.
- You must **actually run** the gate commands and show their output in the final report. Never claim success from reading code. If you cannot run something, say exactly what and why.
- Starting the app with a valid `.env` must not crash. Starting it with an invalid or missing config must exit with one clear, actionable message that lists every problem (which variable, what is wrong, where to fix it), never a stack trace.

### 1.5 No hallucination, strict
- Never invent model IDs, prices, context windows, tiers, tool names, API fields, package names, versions, function names or CLI flags.
- Model IDs come from the provider's live list API (when it has one) intersected with the `.models` file. Prices and tiers come only from `.models`. Tools come only from the tool registry (or are explicitly proposed and approved). Unknown values are `null` and shown as "unknown".
- Framework and library APIs change. Verify each one you use (section 0 rule 5, and Appendix A).
- The LLM must never do arithmetic or recall facts it was not given. Cost math, model eligibility, effort enforcement, naming and timestamps are deterministic code.

### 1.6 Type safety, strict
- Decisions are made by validated Pydantic models. The planner returns a typed `Plan` (structured output). Invalid output is rejected and retried with the errors, never accepted.
- `mypy --strict` passes. No `Any` unless unavoidable and commented. No `# type: ignore` without a reason.
- Closed sets are enums or `Literal`, not bare strings.

### 1.7 uv only
- Use **uv** for everything: environments, dependencies, locking, running. **Never** use `pip`, `pip install`, `python -m pip`, `virtualenv`, `poetry`, or `requirements.txt` anywhere (code, docs, scripts, generated projects).
- Commands: `uv init`, `uv add`, `uv add --dev`, `uv sync`, `uv sync --locked`, `uv lock`, `uv run <cmd>`. Verify flags with `uv --help` / `uv <cmd> --help` before using them.
- Commit `pyproject.toml`, `uv.lock` and `.python-version`.

### 1.8 Secrets and safety
- Never put a token in a git remote URL or `.git/config`. Never include secrets in OTEL spans, eval results, logs, or error messages (a test enforces this).

---

## 2. Product summary

The user gives:
- a **project name** (used for the output folder and the GitHub repo name),
- a **system prompt** describing the job,
- the **providers** to use (one or more; more than one = "mixed"),
- an **effort**: `low`, `medium` (default) or `high`.

The system:
1. Decides how many agents are needed and, for each: role, system prompt, user-prompt template, tools, **model**, and an estimate of calls and tokens. It also proposes evaluation cases.
2. Chooses models by trading quality against cost, governed by the effort rule (section 11).
3. Shows the plan (agents, models, rationale, estimated cost) in a Gradio UI. The user edits and approves.
4. At generation, **asks which framework** the generated project should use: Microsoft Agent Framework (MAF) or AWS Strands Agents.
5. Generates a runnable project by **copying a verified framework template** and writing the user's **specification file** (YAML or JSON) that defines the agents, prompts, models, tools, topology and eval cases; checks that it loads; and on confirmation **creates a GitHub repository** and pushes the code. The app can also **run** the project on request.
6. On request, **evaluates** the generated agents using the chosen framework's own evaluation tooling and writes the **evaluation results** and the **OpenTelemetry traces** into two separate JSON files.

The **planner application itself is written with Microsoft Agent Framework (MAF)** and exposes its operations as **FastAPI** endpoints.

---

## 3. Confirmed decisions (do not re-ask)

| # | Topic | Decision |
|---|-------|----------|
| 1 | Deliverable | Generate a project that builds and runs the agents |
| 2 | Language and typing | Python; Pydantic models for all decisions (the earlier "Pydantic AI for the planner" choice is **superseded** by #12) |
| 3 | Model metadata | Live provider list API for the list, plus a user-maintained `<provider>.models` file for tier, rank, price, context. Providers without a list API use `.models` alone |
| 4 | Tools | Registry file is the source of truth. The planner may only reference registry tools; it may separately propose new tools; only approved proposals are generated as stubs |
| 5 | Topology | Planner decides per prompt among `pipeline`, `orchestrator_worker`, `parallel`; default `orchestrator_worker`; user may override; one-line justification required |
| 6 | Planner model | Strongest eligible model (highest `rank`) of the planner's provider (section 12.1) |
| 7 | Cost estimates | Planner proposes calls and tokens, labeled "estimate", user can edit; cost math is deterministic |
| 8 | Generated-project framework | User chooses at generation time: MAF or AWS Strands Agents (two variants) |
| 9 | Evaluation | Use the chosen framework's own eval tooling; write results and OTEL traces to two separate JSON files |
| 10 | Effort | `low` / `medium` / `high`, default `medium`; `low` = lowest-end models; `high` = top-spectrum models; `medium` = planner decides per task |
| 11 | API and UI | **FastAPI** for endpoints; **Gradio** for UI (recommended, see 5.2) |
| 12 | Planner implementation | Written with **Microsoft Agent Framework**; its tools call the app's own service functions directly; its model can be served by Anthropic, OpenAI, AWS Bedrock, Microsoft Foundry or Google Vertex AI |
| 13 | Tooling | **uv** (never pip) |
| 14 | Publishing | Generated code is pushed to a new GitHub repo named `<project name><timestamp>` (section 16.5) |
| 15 | Configuration | Everything from `.env` and config files; nothing hard-coded |
| 16 | Framework choice | **Confirmed:** the app asks the user which framework (MAF or AWS Strands) and uses it for code generation; one framework per generated project (this confirms assumption A1) |
| 17 | ~~Generated-code quality~~ | **Superseded.** KISS and DRY apply to all template code (section 1) and are machine-checked by `verify-template` |
| 18 | ~~Who writes the generated code~~ | **Superseded by 19.** The LLM no longer writes code at generation time |
| 19 | Generation model | **Confirmed (revisited):** one verified **template project per framework** (MAF, Strands); generating a project = **copy the template + write a spec file + generate tool stubs**; no LLM writes code at generation time |
| 20 | Spec format | **YAML is canonical**, JSON is accepted by the same loader (delegated to us; chosen because prompts are long multi-line text and the spec is human-edited); everything that varies (number of agents, prompts, models, tools, topology, eval cases) lives in this file |
| 21 | Execution | After generation the app can **run** the project (and evaluate it) using the spec; paid runs need an explicit click |
| 22 | Template authoring | **Confirmed:** no automated template-builder agent and no separate codegen prompt files. You write each template by hand (with web search, `uv` and test runs) following section 16.3, and `verify-template` gates it. All template requirements live in this one file |

---

## 4. Assumptions not yet confirmed (implement as written, flag in final report)

| ID | Assumption | Why it is uncertain |
|----|-----------|---------------------|
| A1 | ~~The user picks one framework per generation~~ **Confirmed by the user** (decision 16). | n/a |
| A2 | The old `Environment` (`anthropic`/`openai`/`mixed`) is replaced by a **set of providers** chosen by the user: `anthropic`, `openai`, `bedrock`, `foundry`, `vertex`. One provider = single-provider mode, several = mixed. | The new text adds Bedrock, Foundry and Vertex for the planner; it is unclear whether generated agents may also use them |
| A3 | `APP_ENV` in `.env` selects the **deployment stage** (`local`, `dev`, `staging`, `prod`) and only changes log format and whether error details are shown. Credentials per provider are also read from `.env`. | "Environment this app's code runs in is chosen from the environment file" could mean a cloud runtime (AWS/Azure/GCP) |
| A4 | Repo name = sanitized project name + a separator from `.env` + timestamp formatted with `%d%m%y%H%M%S` (format string also in `.env`), in the timezone from `.env`. | Separator and timezone were not specified |
| A5 | Effort applies to the **whole plan** (all agents), not per agent. | Not specified |
| A6 | The eval LLM judge defaults to the highest-rank eligible model among the plan's providers, overridable in `.env`. | Not specified |
| A7 | Small additions to support spec-first use: the generated project runs from any spec via `--spec`; the app has an **Upload spec** option and route (`POST /specs/generate`) that validates a user-edited spec and generates from it; the template manifest records supported providers; per-agent optional `temperature` and `max_output_tokens` are in the spec. | Not explicitly requested; easy to drop |

---

## 5. Technology and tooling

### 5.1 Fixed choices
- Python 3.11 or newer (`requires-python` in `pyproject.toml`; verify against MAF and Strands requirements).
- **uv** for packaging (section 1.7).
- **FastAPI** + **uvicorn** for the API.
- **Gradio** for the UI, mounted into the FastAPI app (one process, one port).
- **Microsoft Agent Framework (MAF)** for the planner.
- **Pydantic v2** and **pydantic-settings** for models and settings.
- **PyYAML** for config files, **httpx** for the GitHub REST API (and any plain HTTP), **opentelemetry-sdk** for span capture.
- Dev: **pytest**, **pytest-asyncio** (if needed), **ruff**, **mypy**.
- Provider SDKs only as MAF or the adapters require them. Resolve exact packages by reading the MAF docs (Appendix A); do not guess package names.

### 5.2 Recommendation: Gradio, not Streamlit (put this reasoning in `docs/ARCHITECTURE.md`)
- Gradio mounts directly into FastAPI (`gradio.mount_gradio_app`; verify the name in the installed version): one process, one port, one deployment.
- Gradio is event-driven (handlers, `State`), which fits a multi-step flow with long-running calls (plan, generate, publish, evaluate). Streamlit reruns the whole script on every interaction, which complicates long calls and multi-step state, and it needs a separate server.
- Trade-off: Streamlit has richer layout and custom components. This app does not need them.

### 5.3 Providers the app can talk to
`anthropic`, `openai`, `bedrock` (Amazon Bedrock), `foundry` (Microsoft Foundry), `vertex` (Google Vertex AI). MAF's documentation lists chat clients for these backends (Appendix A); the exact client class and constructor arguments per provider **must be verified in the installed MAF packages**. Pass credentials explicitly from `Settings` to client constructors; never rely on ambient environment variables or framework defaults.

---

## 6. Configuration: `.env`

One `Settings` class (pydantic-settings), loaded once at startup in `main`, passed explicitly to functions. No module-level globals reading the environment. `.env.example` lists every variable with an empty value and a one-line comment. A test enforces `Settings` fields, `.env.example` and `docs/CONFIGURATION.md` stay in sync.

### 6.1 App-wide variables
| Variable | Required | Meaning |
|----------|----------|---------|
| `APP_ENV` | yes | `local`, `dev`, `staging`, `prod` (A3) |
| `API_HOST`, `API_PORT` | yes | uvicorn bind address |
| `UI_MOUNT_PATH` | yes | Path where Gradio is mounted |
| `LOG_LEVEL` | yes | Standard logging level |
| `STATE_DIR` | yes | Directory where plan state (JSON files) is stored |
| `OUTPUT_DIR` | yes | Where generated projects are written |
| `MODELS_DIR` | yes | Directory of `<provider>.models` files |
| `TEMPLATES_DIR` | yes | Directory holding one verified template per framework (`<framework>/`) |
| `SPEC_FILENAME` | yes | File name of the spec written into a generated project (for example an `.yaml` name) |
| `SPEC_FORMAT` | yes | `yaml` or `json`: format the app writes (the template loader accepts both) |
| `POLICY_PATH` | yes | Policy file |
| `TOOLS_REGISTRY_PATH` | yes | Tool registry file |
| `PLANNER_PROMPT_PATH` | yes | Planner system prompt text file |
| `DEFAULT_PROVIDERS` | yes | Comma list of providers pre-selected in the UI |
| `DEFAULT_EFFORT` | yes | `low`, `medium` or `high` (set to `medium` in `.env.example`) |
| `PLAN_MAX_RETRIES` | yes | Re-plan attempts after validation failure |
| `LIST_MODELS_TIMEOUT_SECONDS` | yes | List-models call timeout |
| `REQUEST_TIMEOUT_SECONDS` | yes | LLM call timeout |
| `MODELS_CACHE_TTL_SECONDS` | yes | Cache TTL for list-models results |
| `AGENT_MAX_REQUESTS` | yes | Per-run cap on model requests in generated projects |

### 6.2 Planner model selection
| Variable | Required | Meaning |
|----------|----------|---------|
| `PLANNER_PROVIDER` | yes | Provider that serves the planner (one of section 5.3) |
| `PLANNER_MODEL_ID` | no | Explicit planner model; must be eligible. If unset, use the highest-rank eligible model of `PLANNER_PROVIDER` |
| `TEMPLATE_MAX_FILE_LINES`, `TEMPLATE_MAX_FUNCTION_LINES` | yes | KISS limits enforced on template code by `verify-template` (set 300 and 40 in `.env.example`) |

### 6.3 Provider credentials (validated only for providers in use)
Declared by each provider adapter as a list of required `Settings` fields; verify exact names against each client's documentation.

| Provider | Needs (verify exact names) |
|----------|---------------------------|
| anthropic | API key; optional base URL |
| openai | API key; optional base URL |
| bedrock | AWS region; credentials via the standard AWS chain (profile or keys) |
| foundry | Project endpoint; Azure credential (identity or key) |
| vertex | Google Cloud project and location; Application Default Credentials |

### 6.4 GitHub publishing
| Variable | Required | Meaning |
|----------|----------|---------|
| `GITHUB_TOKEN` | to publish | Token with permission to create repositories |
| `GITHUB_OWNER` | to publish | User or organization that will own the repo |
| `GITHUB_OWNER_IS_ORG` | to publish | `true` if owner is an organization (decides which REST endpoint to call) |
| `GITHUB_API_BASE_URL` | yes | API base URL |
| `GITHUB_REPO_VISIBILITY` | yes | `private` or `public` (set `private` in `.env.example`) |
| `REPO_NAME_SEPARATOR` | yes | String between name and timestamp (may be empty) |
| `REPO_TIMESTAMP_FORMAT` | yes | `strftime` format (set to `%d%m%y%H%M%S` in `.env.example`) |
| `TIMESTAMP_TZ` | yes | IANA timezone name for the timestamp |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL` | to publish | Commit author |
| `GIT_DEFAULT_BRANCH` | yes | Branch name to push |

### 6.5 Evaluation and telemetry
| Variable | Required | Meaning |
|----------|----------|---------|
| `EVAL_MIN_CASES` | yes | Minimum eval cases in a plan |
| `EVAL_PASS_THRESHOLD` | yes | Score in 0..1 that counts as pass |
| `EVAL_REPETITIONS` | yes | Runs per case |
| `EVAL_CASES_PATH` | no | Extra user-supplied cases file |
| `EVAL_JUDGE_PROVIDER`, `EVAL_JUDGE_MODEL_ID` | no | Judge model override (A6) |
| `RUNS_DIRNAME` | yes | Folder name for run outputs inside a project |
| `EVAL_RESULTS_FILENAME` | yes | Name of the evaluation results JSON file |
| `OTEL_TRACES_FILENAME` | yes | Name of the OTEL traces JSON file |
| `OTEL_CAPTURE_CONTENT` | yes | `true`/`false`: include prompt and completion text in spans |

### 6.6 Startup validation
Validate everything at once and report all problems in one message: required variables present, numbers positive, paths exist, enums valid, credentials present for every provider in use (`PLANNER_PROVIDER` plus the selected providers), publishing variables checked only when publishing is requested. Never print secret values.

---

## 7. Config file formats

### 7.1 `<provider>.models` (YAML content, `.models` extension), one per provider in `MODELS_DIR`
```yaml
provider: <one of the providers in 5.3>
models:
  - id: <exact model id as the provider's list API returns it>
    tier: <a tier name defined in the policy file>
    rank: <int; higher = stronger; comparable across ALL providers>
    context_window: <int or null>
    max_output_tokens: <int or null>
    input_price_per_mtok: <number or null>
    output_price_per_mtok: <number or null>
    currency: <string>
    enabled: true
    notes: <optional text>
```
- One loader function, one Pydantic model. Errors for unknown tier, duplicate id, missing field, wrong type, with file context.
- For a provider with no list API, this file **is** the list.
- Ship `*.models.example` with **placeholder IDs and `null` prices**. Do not fill real IDs or prices from memory. `docs/CONFIGURATION.md` tells the user to fill them from the provider's official pages.

### 7.2 Policy file (YAML, `POLICY_PATH`)
```yaml
tiers: [<ordered lowest to highest>]
complexity_min_tier:
  low: <tier>
  medium: <tier>
  high: <tier>
  critical: <tier>
effort_tiers:
  low: [<tier>, ...]       # allowed tiers when effort is low
  high: [<tier>, ...]      # allowed tiers when effort is high (top spectrum)
forbidden_literal_patterns:   # regexes the generated-code checker rejects (hard-coding guard)
  - <regex, e.g. for URLs and key-like strings>
  - <regex for model-id-like strings>
common_dependencies: [<verified package names every generated project may use>]
framework_dependencies:       # the ONLY third-party packages a generated project may declare
  maf: [<verified package names>]
  strands: [<verified package names>]
required_gitignore_entries: [<entries every generated .gitignore must contain>]
```
Validate: every tier referenced exists in `tiers`; every complexity value is mapped; `effort_tiers.low` and `.high` are non-empty; every pattern compiles. `medium` has no entry (all tiers allowed). Patterns, dependency allow-lists and required `.gitignore` entries live here, not in code (no hard-coding). Package names must be **verified** (search or `uv` resolution), never typed from memory; ship placeholders in an example policy file and have the user confirm.

### 7.3 Tool registry (YAML, `TOOLS_REGISTRY_PATH`)
```yaml
tools:
  - name: <unique snake_case>
    description: <what it does>
    input_schema: <JSON Schema object>
    implementation: <"package.module:function">
```
Validated by one model; import paths checked importable at load. Ship `tools.registry` (valid, `tools: []`) and `tools.registry.example`.

### 7.4 Planner prompt (text file, `PLANNER_PROMPT_PATH`)
Contains instructions only. It must contain no model names, prices or tool names; those are injected at runtime from the eligible models and the registry. Ship a good default. Document its placeholders in `docs/CONFIGURATION.md`.

---

## 8. Data contracts (all in `src/<package>/schemas.py`, each defined once)

Enums: `Provider`, `Effort` (`low|medium|high`), `Topology` (`pipeline|orchestrator_worker|parallel`), `Complexity` (`low|medium|high|critical`), `Framework` (`maf|strands`), `EvalKind` (`output_rubric|tool_trajectory`).

Models:
- `ModelInfo`: provider, id, tier, rank, context_window, max_output_tokens, input/output price, currency, enabled, notes.
- `ToolSpec` (name, description, input_schema, `implementation`: an import path, or `null` meaning "generate a stub"), `ToolProposal` (name, description, input_schema, reason, approved: bool = False).
- `Estimate`: calls_per_run, input_tokens_per_call, output_tokens_per_call (all positive ints; always labeled "estimate").
- `AgentSpec`: `name` (unique snake_case), `role`, `system_prompt`, `user_prompt_template` (with `{placeholders}`), `inputs` (declared placeholders), `tools` (names), `complexity`, `model` (provider + model_id), `model_rationale`, `upgrade_justification` (optional), `estimate`, `temperature` (optional), `max_output_tokens` (optional).
- `EvalCase`: name, input (mapping from placeholder name to value for the entry agent), expected_output (optional), rubric (optional), expected_tools (optional list), kinds (list of `EvalKind`).
- `Plan`: `plan_id`, `project_name`, `providers`, `effort`, `topology`, `topology_justification`, `agents` (non-empty), `entry_agent`, `merge_step` (required for `parallel`), `proposed_tools`, `eval_cases`, `framework` (None until generation), `notes`.
- `ProjectSpec` (the content of the spec file, section 16.1): `spec_version` (int), `project_name`, `framework`, `providers`, `effort`, `topology`, `topology_justification`, `entry_agent`, `merge_step`, `tools` (list of `ToolSpec`: the registry tools used by the agents plus approved proposals), `agents`, `eval_cases`. Built from a `Plan` by one pure function `build_spec(plan, registry, approved_tools)`. Strict: unknown keys are errors.
- `ValidationIssue`: code, agent (optional), message, severity (`error|warning`).
- `CostReport`: lines per agent, totals per currency, `partial: bool`.
- `EvalReport` (our neutral result format): framework, framework_version, judge_model, started_at, cases (name, repetition, scores per evaluator, passed, reasons, tools_used, output_excerpt), summary (pass_rate, threshold, passed: bool).
- `OtelDump`: framework, run_id, spans (list of JSON-serializable span dicts, each tagged with the case name where applicable).
- The JSON Schemas of `ProjectSpec` (`spec.schema.json`), `EvalReport` and `OtelDump` are exported by one function from the models. `load_spec` / `dump_spec` (one pair of functions, section 16.1) are the only code that reads or writes spec files in the main app.

Cross-field rules live in the single validator (section 13), not scattered.

---

## 9. Service layer and API

### 9.1 Service layer (`src/<package>/services/`), the only place logic lives
Public functions (each small, typed, tested). Names are binding so every caller uses them:

| Function | Purpose |
|----------|---------|
| `get_provider_status(settings) -> list[ProviderStatus]` | Which providers are enabled and whether credentials are present (booleans only) |
| `discover_models(settings, providers) -> DiscoveryResult` | Section 10 |
| `list_tools(settings) -> list[ToolSpec]` | Registry |
| `create_plan(settings, request) -> Plan` | Runs the planner (section 12) and validator, saves state |
| `replan(settings, plan_id, feedback) -> Plan` | Re-runs the planner with feedback |
| `validate_plan(settings, plan) -> list[ValidationIssue]` | Section 13 |
| `update_plan(settings, plan) -> list[ValidationIssue]` | Saves an edited plan if valid |
| `estimate_cost(settings, plan) -> CostReport` | Section 14 |
| `generate_project(settings, plan_id, framework, approved_tools) -> GenerationResult` | Section 16.4 (copy template + write spec + tool stubs; **no LLM**) |
| `publish_project(settings, plan_id) -> PublishResult` | Section 16.5 |
| `run_evaluation(settings, plan_id) -> EvalRunResult` | Section 17 |
| `run_project(settings, plan_id, user_input) -> RunResult` | Section 16.6 |
| `generate_from_spec(settings, spec_text, filename) -> GenerationResult` | Section 16.4: validates a user-supplied spec (same loader and validator) and generates from it (A7) |
| `verify_template(settings, framework, write_manifest) -> TemplateReport` | Section 16.3.5; developer operation exposed through the CLI (`verify-template`), not HTTP |

State: plans are saved as JSON files in `STATE_DIR` (KISS: no database), written atomically.

### 9.2 FastAPI routes (thin; each only calls one service function)
| Method and path | Calls |
|-----------------|-------|
| `GET /health` | returns `{"status": "ok"}` |
| `GET /providers` | `get_provider_status` |
| `POST /models/discover` | `discover_models` |
| `GET /tools` | `list_tools` |
| `POST /plans` | `create_plan` (body: project_name, system_prompt, providers, effort) |
| `POST /plans/{plan_id}/replan` | `replan` |
| `PUT /plans/{plan_id}` | `update_plan` |
| `GET /plans/{plan_id}` | read state |
| `GET /plans/{plan_id}/cost` | `estimate_cost` |
| `POST /plans/{plan_id}/generate` | `generate_project` (body: framework, approved_tools) |
| `POST /plans/{plan_id}/publish` | `publish_project` |
| `POST /plans/{plan_id}/evaluate` | `run_evaluation` |
| `POST /plans/{plan_id}/run` | `run_project` (body: user_input) |
| `POST /specs/generate` | `generate_from_spec` (A7) |
| `GET /plans/{plan_id}/spec` | returns the spec file text |
| `GET /plans/{plan_id}/runs/{run_id}/evaluation` | returns the eval results JSON |
| `GET /plans/{plan_id}/runs/{run_id}/otel` | returns the OTEL traces JSON |

Rules: request and response bodies are Pydantic models from `schemas.py`; errors map typed exceptions to HTTP status with a short message (never a stack trace, never secrets); long-running endpoints may be `async`; the OpenAPI schema must generate without errors. `docs/API_REFERENCE.md` lists every route; a test fails if a route is missing from it.

---

## 10. Provider layer and model discovery

### 10.1 Provider adapter (exactly one small module per provider; the only multi-implementation seam besides frameworks)
Each adapter exposes:
- `supports_listing: bool`
- `required_settings: list[str]`
- `list_model_ids(settings) -> list[str]` (only if listing is supported; verify the real list API for each provider and handle pagination)
- `make_maf_chat_client(settings, model_id)` (used by the planner; the main app never builds Strands models, because framework code lives in the templates)

If a provider has no usable list API (verify; do not assume), set `supports_listing = False` and use its `.models` file alone.

### 10.2 `discover_models(settings, providers) -> DiscoveryResult`
1. For each requested provider get API IDs (or none) and load its `.models` file.
2. **Eligible** = IDs present in both the API list and `.models` (for non-listing providers: all enabled entries), minus `enabled: false`.
3. Also report `unclassified` (in API, not in `.models`; never auto-selected) and `stale` (in `.models`, not in API; excluded).
4. Empty eligible set for a requested provider = clear error naming the provider and file.
5. If listing fails (network or auth), raise `ProviderError`. **Never silently fall back** to `.models`. The UI may offer an explicit, off-by-default toggle "use .models only for this provider".
6. Cache results for `MODELS_CACHE_TTL_SECONDS` using one simple mechanism.

---

## 11. Effort rules (deterministic, enforced by code)

| Effort | Allowed models | Who chooses | Rule |
|--------|----------------|-------------|------|
| `low` | Eligible models whose tier is in `effort_tiers.low` | **Code** (function `assign_models_for_effort`) | Every agent, including the orchestrator, gets the cheapest allowed model (lowest total price; if prices unknown, lowest rank; ties by provider then id) |
| `high` | Eligible models whose tier is in `effort_tiers.high` | **Code** | Every agent gets the highest-`rank` allowed model (ties by provider then id) |
| `medium` (default) | All eligible models | **Planner**, checked by validator | Per agent: tier must be at or above `complexity_min_tier[complexity]`; pick the cheapest adequate model; choosing a pricier one needs `upgrade_justification` |

Notes:
- For `low` and `high`, the planner still decides agents, prompts, tools, topology and estimates; the code overwrites the model fields afterwards, and the validator confirms them.
- If `effort_tiers` for the chosen effort leaves no eligible model in the selected providers, return a clear error (which effort, which providers, which tiers); never silently fall back.
- In `mixed` mode with `medium`, the planner may combine providers per agent.
- The effort and the resulting rule are shown in the UI and written into the plan notes.

---

## 12. The planner (Microsoft Agent Framework)

### 12.1 Planner model
`PLANNER_PROVIDER` plus `PLANNER_MODEL_ID` (optional). Default: the highest-`rank` eligible model of `PLANNER_PROVIDER` (ties by id). The planner provider is independent of the user's selected providers for the generated agents, but its credentials must be valid. Verify how to build a MAF chat client for each of the five providers (Appendix A).

### 12.2 Implementation
- A MAF agent whose output is the typed `Plan` (structured output). **Verify** in the installed MAF version how to request structured output (response format option) and how to register Python functions as tools.
- Prompt = the planner prompt file + one machine-generated context block (one function builds it) containing: eligible models (provider, id, tier, rank, context window, prices or "unknown"), the tier order and policy, the effort and its rule, the tool registry, and the user's system prompt and project name.
- **Planner tools** (plain functions registered with the MAF agent) call the **service layer directly**, not over HTTP: `list_tools`, `discover_models` (read-only summary), `validate_plan`, `estimate_cost`. This lets the planner check its own draft before returning it. These are the same functions the FastAPI routes call (DRY).
- Retry loop (one implementation): if `validate_plan` returns errors, feed the exact messages back, up to `PLAN_MAX_RETRIES`; then fail with the issues shown to the user.
- The planner must: decompose into the **fewest** agents that produce good output; give each agent one clear responsibility; rate complexity honestly; pick topology with a one-line justification; use registry tools only; propose new tools only when needed and separately; give estimates; write at least `EVAL_MIN_CASES` eval cases covering normal and edge inputs; never invent models or tools.

### 12.3 Topology meanings
- `pipeline`: fixed order, each output feeds the next.
- `orchestrator_worker`: one orchestrator delegates to specialists via tools (default).
- `parallel`: independent agents run concurrently, then a declared merge step combines results.
A one-agent plan is valid when one agent suffices.

---

## 13. Plan validator (one function; used by the planner loop, UI edits, generator)

Return `list[ValidationIssue]`; a plan is valid iff no `error`.
1. Unique, snake_case agent names; non-empty agents; `entry_agent` exists.
2. Every agent model is in the eligible set for its provider and the provider is in `plan.providers`.
3. Effort rule (section 11): `low`/`high` model equals the code-assigned model; `medium` tier >= `complexity_min_tier[complexity]`.
4. Cheapest-adequate rule for `medium` (needs `upgrade_justification` when violated; if prices unknown, emit a warning "cannot verify cost optimality").
5. Every tool name resolves to the registry or to a proposal.
6. Template placeholders are all in `inputs`.
7. Topology consistency (orchestrator + workers; linear order for pipeline; merge step for parallel).
8. Estimates are positive integers.
9. `eval_cases` count >= `EVAL_MIN_CASES`; each case input keys match the entry agent's `inputs`.
10. If `plan.framework` is set: every agent's provider is listed in `supported_providers` of that framework's template manifest (section 16.2); otherwise an error naming the agent, provider and framework.

---

## 14. Cost estimation (deterministic)

`cost = calls * (input_tokens * input_price + output_tokens * output_price) / 1_000_000` per agent, in the model's currency. Null price: line shows "price unknown", excluded from totals, and totals are labeled "partial". Never sum different currencies. All planner-provided counts are labeled "estimate". Editing an estimate recomputes via the same function. Also compute an **evaluation cost estimate** (cases x repetitions x agent estimates, plus the judge model's calls) so the UI can ask for confirmation before running evaluation.

---

## 15. UI (Gradio, mounted at `UI_MOUNT_PATH`)

Handlers only call service functions. Required screens/components:
1. **Inputs**: project name, system prompt, provider multi-select (default `DEFAULT_PROVIDERS`), **effort selector** (`low`/`medium`/`high`, default `DEFAULT_EFFORT`, with a one-line description of each), "Create plan". An **Upload spec** option lets the user skip planning: it validates a user-edited spec file (YAML or JSON) and continues at generation (the framework is read from the spec) (A7).
2. **Model discovery report** (collapsible): eligible, unclassified, stale, planner model and why.
3. **Plan view**: topology and justification; agents table (name, role, complexity, provider, model, tier, tools, estimated calls and tokens, estimated cost, rationale); editable per-agent system prompt and user template; model dropdown restricted to eligible models of selected providers (disabled for `low`/`high` because code assigns them); editable estimates; proposed tools with approve checkboxes; eval cases (editable); cost summary labeled "estimate" and "partial" where applicable. Every edit calls `update_plan` and shows issues inline; **Generate is disabled while errors exist**.
4. **Framework question** at generation time: radio `Microsoft Agent Framework` / `AWS Strands Agents` (no default; user must choose). Then **Generate**.
5. **Generation result**: output path, the generated **spec file** shown with a Download button (YAML by default), results of the generation checks (spec loads, tools resolve, code compiles), and the exact commands to run it. No code is generated by an LLM at this step.
6. **Publish to GitHub**: shows the exact repo name that will be created (section 16.5) and the owner and visibility, requires an explicit confirm click, then shows the repo URL.
7. **Run and Evaluate** (separate buttons): an input box for **Run**; each shows its estimated cost, requires an explicit confirm click, then shows the output or evaluation summary, with links to the output file and to the two JSON files (evaluation results, OTEL traces).
8. Buttons: **Re-plan with feedback**, **Reject**.
9. Show errors as short messages (details go to the logger). Never show secrets.

---

## 16. Generation, variants and publishing

### 16.0 Approach (confirmed): verified template + spec file, no LLM at generation time

Everything that varies between agent projects (number of agents, their prompts, models, tools, topology, eval cases) is **data** in one spec file. Everything that does not vary is **code** in a template that is written and verified once per framework.

- **Phase A, write a template (once per framework, and again only when dependencies, the spec version or the framework change):** you write the whole template project by hand following section 16.3, run `verify-template` until it passes, and commit it under `TEMPLATES_DIR/<framework>/` with its manifest.
- **Phase B, generate a project (every time; no LLM, no network except optional `uv` calls):** copy the template, write the spec file, generate tool stubs deterministically (section 16.4).
- **Phase C, run or evaluate (on request):** `uv run python run.py --spec <spec>` or `eval.py --spec <spec>` inside the project (sections 16.6 and 17).

### 16.1 The spec file

- **Format: YAML is canonical; JSON is accepted.** One loader function picks the parser by extension (`.json` uses the json module, anything else uses safe YAML loading) and both feed the same strict Pydantic model `ProjectSpec`. Why YAML (put this reasoning in `docs/SPEC_FORMAT.md`): prompts are long multi-line text, YAML block scalars keep them readable and diffable, comments are allowed, and the file is edited by people. JSON is accepted for tool-generated specs. YAML's known pitfalls are neutralized by: safe loading only, strict types (a bare `no` or `1.0` cannot silently become a different type), unknown keys forbidden (typos fail loudly), error messages that name the field path, and an exported JSON Schema (`spec.schema.json`) for editor validation.
- **File name and format** written by the app come from `SPEC_FILENAME` and `SPEC_FORMAT`.
- **Versioning:** `spec_version` is required. A template rejects a version it does not support with a clear message.
- **Annotated example** (the exact field set; ship four complete examples as fixtures in `contract_tests/specs/`: single agent, orchestrator with workers, pipeline, parallel with merge):
```yaml
spec_version: 1
project_name: <string>
framework: maf            # maf | strands
providers: [<provider>]   # providers used by the agents
effort: medium            # low | medium | high
topology: orchestrator_worker   # pipeline | orchestrator_worker | parallel
topology_justification: <one line>
entry_agent: <agent name>       # orchestrator, first pipeline agent, or parallel entry
merge_step: null                # agent name, required for parallel
tools:
  - name: <snake_case>
    description: <text>
    input_schema: {type: object, properties: {}, required: []}
    implementation: "package.module:function"   # or null => stub in tools/<name>.py
agents:
  - name: <snake_case>
    role: <one line>
    system_prompt: |
      <multi-line prompt>
    user_prompt_template: |
      <text with {placeholders}>
    inputs: [<placeholder names>]
    tools: [<tool names>]
    model: {provider: <provider>, id: <model id>}
    temperature: null
    max_output_tokens: null
    complexity: medium            # low | medium | high | critical
    model_rationale: <text>
    estimate: {calls_per_run: 1, input_tokens_per_call: 1, output_tokens_per_call: 1}
eval_cases:
  - name: <text>
    input: {<placeholder>: <value>}
    expected_output: null
    rubric: <text or null>
    expected_tools: []
    kinds: [output_rubric]        # output_rubric | tool_trajectory
```
- **Two validators, one truth:** the main app validates a spec with the plan validator (section 13); the template validates shape plus the checks needed to run safely (unique agent names, entry agent exists, placeholders are declared, topology consistency, model object present). They cannot share code (the template is standalone), so **one set of fixture specs, valid and invalid, in `contract_tests/specs/` defines the expected behavior and both sides are tested against it**.
- Secrets never appear in a spec file.

### 16.2 Template project contract (defined once in the main repo as machine-readable `contract.py`; used by `verify-template` and by `run_project`; this section is its human-readable form)

```
<TEMPLATES_DIR>/<framework>/
├── README.md                 # short: the spec file drives everything; uv commands only
├── pyproject.toml            # uv project; dependencies only from the policy allow-lists
├── uv.lock                   # produced by `uv lock`
├── .python-version
├── .gitignore                # includes every required entry
├── .env.example              # keys == Settings fields, empty values
├── template.yaml             # manifest, written only by a passing `verify-template --write-manifest`
├── src/<project_pkg>/
│   ├── settings.py           # Settings + load_settings() + require_credentials(settings, providers)
│   ├── spec_model.py         # ProjectSpec models + load_spec(path) -> ProjectSpec
│   ├── tool_loader.py        # resolve_tools(spec) -> dict[str, Callable]
│   ├── providers.py          # make_model(settings, provider, model_id); supported_providers() -> set[Provider]
│   ├── agents.py             # build_agent(spec, settings, tools); run_topology(spec, user_input) -> str
│   ├── telemetry.py          # capture_spans(...); dump_spans(...) writes the OTEL JSON file
│   └── evaluation.py         # evaluate(spec, cases) -> EvalReport; write_eval_report(report, path)
├── tools/__init__.py         # empty; the host adds stub modules per project
├── tests/                    # fast tests with fake models
├── run.py                    # --spec --input --input-file --otel-out --validate-only
└── eval.py                   # --spec
```
Contract rules:
- Exact module names and function signatures are binding (the contract tests import them).
- **Runtime variable names** (`RUNTIME_VARIABLES`, part of `contract.py`): the template's `Settings` must read these exact names, which equal the main app's names so the host can pass them: `SPEC_PATH`, `REQUEST_TIMEOUT_SECONDS`, `AGENT_MAX_REQUESTS`, `EVAL_REPETITIONS`, `EVAL_PASS_THRESHOLD`, `EVAL_JUDGE_PROVIDER`, `EVAL_JUDGE_MODEL_ID`, `RUNS_DIRNAME`, `EVAL_RESULTS_FILENAME`, `OTEL_TRACES_FILENAME`, `OTEL_CAPTURE_CONTENT`. **Credential variable names** (`CREDENTIAL_VARIABLES`) per provider come from the main app's provider adapters (`required_settings`, section 10.1), defined once.
- `run.py` and `eval.py` are thin; no logic is duplicated between them (DRY). `run.py --validate-only` loads the spec, checks credentials for the providers used and resolves tools; it builds no agents and calls no model.
- The template contains **no content from any spec** and no prompt, model ID, price, URL or limit literal.
- Never rely on a framework default model or provider; every agent gets an explicit model from `providers.make_model`.
- **Manifest `template.yaml`:** `framework`, `spec_version` supported, `supported_providers` (read from the verified template's `supported_providers()`), `verified_at`. The app refuses to use a template that has no manifest. The main app reads it for validator rule 10 and for compatibility checks; it is the only way the main app learns what a template supports.

### 16.3 Template specification and verification (Phase A: done by you, by hand)

You write one template per framework: `templates/maf/` and `templates/strands/`. Use your tools: search the web, read installed package source and signatures, run `uv`, run tests. No LLM is called by the application to write code. A template is plan-agnostic: at run time it loads a spec file and builds and runs exactly what the spec says.

#### 16.3.1 Rules specific to templates (section 1 applies in full; these only add)
- **Spec-agnostic.** The number of agents and every prompt, model, tool, topology choice and eval case come from the spec. Swapping the spec changes behavior with no code change. The template contains no content from any example spec (no prompts, no agent names); `verify-template` greps for it.
- **Explicit models.** Never rely on a framework default model or provider. Every agent gets a model object from `providers.make_model`; the judge model is explicit too.
- **Dependencies** only from `common_dependencies` and `framework_dependencies[framework]` in the policy file. Verify package names by resolving them with `uv` or from official docs; never type them from memory.
- **Honest provider coverage.** Implement a provider only after verifying its constructor and parameters from the installed package or its documentation. Anything you cannot verify is left out, raises `UnsupportedProviderError`, and is recorded in `docs/FRAMEWORKS.md`. The manifest lists exactly what works.
- **Logging and errors.** Use `logging.getLogger(__name__)`; `print` only in `run.py` and `eval.py` for final results. No top-level side effects (no network, no file writes, no environment reads at import time). Invalid configuration or spec fails with one clear message (what is wrong, which field or variable, how to fix it), never a stack trace.
- **Size limits** are the `TEMPLATE_MAX_*` settings (300 lines per file and 40 per function in `.env.example`).

#### 16.3.2 Module requirements
- `pyproject.toml`: a `uv` project; `requires-python` consistent with the framework; allowed dependencies only; pytest, ruff and mypy as a dev group; strict ruff and mypy settings.
- `.gitignore`: every entry in `required_gitignore_entries` from the policy file.
- `.env.example`: one line per `Settings` field, empty values, a one-line comment each. Its keys must exactly equal the `Settings` fields.
- `settings.py`: one `Settings` class (pydantic-settings) containing every `RUNTIME_VARIABLES` name and the credential fields from `CREDENTIAL_VARIABLES`. Credentials are optional fields; `require_credentials(settings, providers)` raises ONE error listing every missing credential and is called only for the providers the loaded spec uses. `load_settings()` reports all configuration problems at once.
- `spec_model.py`: Pydantic models matching `spec.schema.json` with unknown keys forbidden and strict types; `load_spec(path)` reads `.json` with the json module and any other extension as safe YAML, validates, raises one error naming the field path, and rejects an unsupported `spec_version` with a clear message.
- `tool_loader.py`: `resolve_tools(spec)` returns a name-to-callable mapping: import the `implementation` path when present, otherwise import the stub `tools/<name>.py`. A missing or unimportable tool is one clear error naming the tool.
- `providers.py`: `make_model(settings, provider, model_id)` through a dispatch table keyed by the provider enum, one small builder per verified provider, credentials taken from `settings` and passed explicitly; `supported_providers()` derived from the dispatch table (single source of truth); anything else raises `UnsupportedProviderError`.
- `agents.py`: `build_agent(spec, settings, tools)` and `run_topology(spec, user_input)`; one function builds an agent from an `AgentSpec` (no per-agent code), one runs the topology. Enforces `AGENT_MAX_REQUESTS` and `REQUEST_TIMEOUT_SECONDS`, applies optional `temperature` and `max_output_tokens`, fills `user_prompt_template` placeholders from the input (a missing key raises an error naming the agent and the key).
- `telemetry.py`: `capture_spans(...)` installs an in-memory OpenTelemetry exporter once, before agents are created, clears it per case, tags spans with the case name; `dump_spans(...)` writes the OTEL traces JSON file named by `OTEL_TRACES_FILENAME`; honors `OTEL_CAPTURE_CONTENT`; always strips secrets.
- `evaluation.py`: `evaluate(spec, cases)` runs each case `EVAL_REPETITIONS` times through `run_topology` under `capture_spans`, scores with the framework's native evaluation tooling and the explicit judge model, and returns an `EvalReport` (conversion from native results in ONE function); `write_eval_report(report, path)` writes the evaluation results JSON named by `EVAL_RESULTS_FILENAME`. The two JSON files are separate.
- `tools/__init__.py`: empty.
- `run.py` and `eval.py`: thin; they call the same package functions (no duplicated logic). `eval.py` prints a summary and exits non-zero when the pass rate is below `EVAL_PASS_THRESHOLD`. The spec path comes from `--spec` or `SPEC_PATH`; neither given means a clear error.
- `tests/`: a few fast tests with fake models: each example spec loads, an invalid spec is rejected with a field-path message, settings and `.env.example` agree, a topology run returns text, `--validate-only` works. No network, no real keys.
- `README.md`: short; the spec file drives everything, how to configure `.env`, how to run, validate and evaluate; `uv` commands only.

#### 16.3.3 MAF template notes
Verify every name below against the installed packages and Appendix A before use.
- `providers.py`: build the MAF chat client per provider with explicit arguments from `settings`. MAF's provider documentation lists Anthropic as reachable via Anthropic, Foundry, Amazon Bedrock or Vertex AI, and Gemini via the Gemini API or Vertex AI; check which client each of the five providers needs. Do not rely on a client reading ambient environment variables.
- `agents.py` topologies (use a MAF-native primitive only if you have verified it exists; otherwise simple async code): `pipeline` runs agents in spec order with each output as the next input; `orchestrator_worker` exposes each worker to the orchestrator `spec.entry_agent` as a tool that runs the worker (build workers once); `parallel` runs the independent agents concurrently then the `merge_step` agent over all results; a single-agent spec runs that agent.
- `evaluation.py`: use the **local** evaluators of the MAF core evaluation framework only; never Foundry-hosted evaluators. `output_rubric` uses a judge evaluator built on the explicit judge model; `tool_trajectory` compares tools actually called to `expected_tools`.
- `telemetry.py`: MAF emits OpenTelemetry natively; add no manual spans except the case tag.
- Keep public functions `async` where the framework is async; scripts call them with `asyncio.run`; never block the event loop.

#### 16.3.4 Strands template notes
Verify every name below against the installed packages and Appendix A before use.
- Strands' default model provider is reported to be Bedrock: **never create an `Agent` without an explicit model**. The contract tests check this.
- `providers.py`: build the Strands model class per provider with explicit client arguments from `settings`; for a provider Strands has no class for, raise `UnsupportedProviderError`.
- `agents.py` topologies (use a Strands-native primitive only if verified; otherwise simple async code): `pipeline` as a linear graph or sequential calls; `orchestrator_worker` as agents-as-tools; `parallel` as parallel nodes or concurrent calls then the merge agent; a single-agent spec runs that agent.
- `evaluation.py`: use the Strands Evals package (a separate dependency) mapping `output_rubric` to an output evaluator with the case rubric and the **explicit judge model** (evaluators may default to their own judge: override it), and `tool_trajectory` to a trajectory check; run each case under `capture_spans`.
- `telemetry.py`: `capture_spans` owns exporter installation; do not install a second exporter; use the Strands Evals telemetry helper only if you have verified how it composes with `capture_spans`.

| Topology | MAF template | Strands template |
|----------|--------------|------------------|
| `pipeline` | sequential workflow/orchestration or ordered loop | linear graph or sequential agent calls |
| `orchestrator_worker` | workers exposed as tools to the orchestrator | agents-as-tools |
| `parallel` | concurrent workflow or `asyncio.gather`, then merge agent | parallel graph nodes or `asyncio.gather`, then merge agent |

Do **not** add Strands to the main app's dependencies; each template is verified in its own uv environment.

#### 16.3.5 `verify-template` (the gate; one function `verify_template(template_dir, framework, write_manifest)`, exposed as CLI `verify-template --framework <f> [--write-manifest]`)
Runs inside the template's own uv environment and reports every failure at once:
1. **Files:** only paths allowed by `contract.py`; no `plan.json`, no spec files, no secrets.
2. **Dependencies:** every dependency in `pyproject.toml` is in the policy allow-lists; `uv lock` and `uv sync --locked` succeed; no `pip`, `requirements.txt` or other package managers in any file.
3. **Static:** `uv run python -m compileall`, `ruff check`, `mypy --strict`.
4. **Import resolution:** parse all code with `ast`; every imported module and name resolves in the template's environment.
5. **KISS:** file and function sizes within `TEMPLATE_MAX_*` (measured with `ast`).
6. **No hard-coding:** no literal matching `forbidden_literal_patterns`; no string from the example specs appears in the code.
7. **DRY:** the duplicate-code detector (section 20.5) over the template code.
8. **Hygiene:** `.gitignore` has every required entry; `.env.example` keys exactly equal the `Settings` fields and include every `RUNTIME_VARIABLES` and `CREDENTIAL_VARIABLES` name; no secret-looking strings.
9. **Contract tests** (`contract_tests/<framework>/`, written by you; run against the template with fake models, a fake judge and fake credentials, no network, **against all four example specs plus the invalid fixtures**): required modules and signatures exist; every agent gets an explicit model; `make_model` works for every supported provider with fake credentials and no network access; each topology produces output; swapping the spec changes the number of agents and the prompts with no code change; `run.py --validate-only`, `run.py --input` and `eval.py` run end to end; both JSON files validate against `EvalReport` and `OtelDump` and contain no secrets; invalid specs are rejected with a field-path message.
10. The template's **own tests** pass.
With `--write-manifest`, a fully passing run writes `template.yaml` (framework, supported `spec_version`, `supported_providers` read from the template's `supported_providers()`, `verified_at`). Never commit a template that fails verification, and never hand-write the manifest.

#### 16.3.6 Workflow
Write the template, run `verify-template`, fix, repeat, then `verify-template --write-manifest` and commit. Re-do this when the framework, its dependencies or `spec_version` change. If a provider builder cannot be verified, leave it out (see 16.3.1).

### 16.4 Generate flow (`generate_project`, Phase B, no LLM)
1. Require a valid plan, a chosen `framework`, and the approved tool proposals. Set `plan.framework`. Read `TEMPLATES_DIR/<framework>/template.yaml`; fail clearly if the template is missing, was built for another `spec_version`, or does not support a provider used by the plan.
2. Build the `ProjectSpec` with `build_spec` and validate it with the plan validator (section 13).
3. Create `OUTPUT_DIR/<repo_name_base>/` (`repo_name_base` is the sanitized project name, section 16.5) and **copy the template tree byte for byte** (including `uv.lock`; excluding caches and virtual environments).
4. Write the spec file with `dump_spec` using `SPEC_FILENAME` and `SPEC_FORMAT`.
5. **Tool stubs (deterministic, one function `render_tool_stub(tool) -> str`):** for every tool whose `implementation` is `null`, write `tools/<name>.py`: a typed function named after the tool, docstring from the description, parameters mapped from the tool's JSON Schema (supported: string, integer, number, boolean, arrays of these, objects as `dict[str, object]`; anything else is a clear generation-time error), returning a structured "not implemented" result instead of raising. `run.py` prints a warning listing unimplemented tools at startup. Stubs must compile and pass `mypy --strict` (tested).
6. **Checks (cheap, offline):** `compileall` on the project; load the spec with the project's own `spec_model.load_spec`; `run.py --validate-only`. Report each result; never claim success on failure. (Full verification already happened when the template was built.)
7. **Never modify template files.** The only differences between the output and the template are the spec file and the tool stubs (a test asserts this). A test also asserts that no LLM client is called during generation.

### 16.5 GitHub publishing (`publish_project`)
1. **Repo name (deterministic function, tested):** `sanitize(project_name) + REPO_NAME_SEPARATOR + timestamp`, where `timestamp = now(TIMESTAMP_TZ).strftime(REPO_TIMESTAMP_FORMAT)` (`ddmmyyhhmmss` form in `.env.example`).
   - `sanitize`: lowercase, spaces and unsupported characters to `-`, collapse repeats, trim leading/trailing `-`/`.`; allowed characters are letters, digits, `-`, `_`, `.`; reject (clear error) if empty after sanitizing; keep total length within GitHub's limit (verify the limit; truncate the name part, never the timestamp).
   - The same sanitized base is used for the local folder; the timestamp is added at publish time, and the UI shows the final name before the user confirms.
2. **Create the repo** with the GitHub REST API via httpx (verify endpoints: create for the authenticated user vs. for an organization, chosen by `GITHUB_OWNER_IS_ORG`). Visibility from `GITHUB_REPO_VISIBILITY`. Do not auto-init (we push our own commit).
3. **Push** using the `git` CLI via subprocess with an argument list (no shell). Authenticate **without writing the token to disk or into the remote URL** (for example via an HTTP auth header passed on the command line or an askpass helper; verify a safe method). Commit author from `GIT_AUTHOR_*`, branch from `GIT_DEFAULT_BRANCH`.
4. Never commit `.env`, `runs/`, `.venv`, caches (enforced by the generated `.gitignore` and a test that scans the staged file list).
5. Return the repo URL. On failure (repo exists, auth, network), return a clear message and leave the local project intact.
6. Publishing happens only on explicit user confirmation. The app never pushes automatically.

### 16.6 Run (`run_project`, Phase C)
- Triggered only by an explicit user click after the estimated cost is shown (a run makes paid model calls).
- Runs `uv run --project <project dir> python run.py --spec <spec file> --input <text>` in a subprocess (argument list, no shell), with a timeout from settings. The subprocess environment is built from the main app's settings: the `RUNTIME_VARIABLES` and only the credential variables (`CREDENTIAL_VARIABLES`) of the providers the spec uses, **passed in the process environment and never written to disk**. The judge variables follow assumption A6.
- Output text is saved to `<project>/<RUNS_DIRNAME>/<run_id>/` (run_id = uuid4 hex) next to the OTEL file when requested; the response returns the text and paths. Errors from the subprocess are shown as a short message (stderr is logged with secrets redacted).

---

## 17. Evaluation and OpenTelemetry (generated projects; triggerable from the app)

### 17.1 Use the framework's native tooling (verify names in the installed versions; see Appendix A)
- **MAF variant:** the evaluation framework in the core MAF package (reported functions `evaluate_agent`, `evaluate_workflow`, types `EvalItem`, `EvalResults`, and `LocalEvaluator`). Use **local** evaluators only; the Foundry-hosted evaluators require cloud resources and are out of scope.
- **Strands variant:** the separate Strands Evals package (reported: `Case`, `Experiment`, evaluators such as `OutputEvaluator`, `TrajectoryEvaluator`, `HelpfulnessEvaluator`, `GoalSuccessRateEvaluator`, telemetry helper `StrandsEvalsTelemetry`, `run_evaluations`).
- LLM-judge evaluators need a judge model: build it **explicitly** with the template's `providers.make_model` using the judge settings (A6); never rely on the framework's default judge (it may default to a provider the user did not configure).

### 17.2 Neutral mapping
Plan `EvalCase` and `EvalKind` map to each framework's native cases and evaluators inside the adapter's `evaluate`. `output_rubric` uses the rubric with the judge. `tool_trajectory` checks `expected_tools`. Native results are converted to the neutral `EvalReport` by **one** function per framework; everything after that is shared.

### 17.3 Two separate JSON files per run
Written to `<project>/<RUNS_DIRNAME>/<run_id>/` (run_id = uuid4 hex):
1. `EVAL_RESULTS_FILENAME`: the serialized `EvalReport` (framework, version, judge model, per-case scores and reasons, pass or fail, summary and threshold).
2. `OTEL_TRACES_FILENAME`: the serialized `OtelDump` (every span captured during the run: name, trace/span ids, parent, start/end, status, attributes, events; tagged with case name).
They are **separate files**. One shared function writes each (DRY). Both are validated by their Pydantic models before writing.

### 17.4 OTEL capture (one shared function in `telemetry.py`)
- Install an OpenTelemetry in-memory span exporter once, **before** agents are created; clear it per case; tag spans with the case name via a span attribute (verify each framework's way of setting trace attributes).
- Use the framework's own OTEL instrumentation (MAF has built-in OpenTelemetry observability; Strands emits OTEL traces); do not add manual spans except the case tag.
- `OTEL_CAPTURE_CONTENT=false` removes prompt/completion text from the dump (verify how each framework toggles capturing sensitive content). Secrets are always stripped. A test asserts no configured secret value appears in either file.

### 17.5 Running
- `uv run python eval.py --spec <spec file>` runs every case x `EVAL_REPETITIONS`, writes both files, prints the summary, exits non-zero if the pass rate is below `EVAL_PASS_THRESHOLD`.
- `POST /plans/{id}/evaluate` runs this via `uv run --project <generated dir> python eval.py --spec <spec file>` (environment built as in section 16.6) in a subprocess (keeps framework dependencies isolated) and returns the file paths. Evaluation makes real model calls and costs money: it never runs automatically, only after the user confirms the cost estimate.
- Evaluation failing (low pass rate) is a **result**, not a build failure; the quality gates only check the pipeline produces valid files. Tests use fake models and a fake judge (no network).

---

## 18. Main project layout

```
.
├── prompt.md
├── pyproject.toml            # uv project
├── uv.lock
├── .python-version
├── .env.example
├── .gitignore
├── config/
│   ├── policy.yaml
│   ├── tools.registry
│   ├── tools.registry.example
│   └── planner_prompt.txt
├── models/
│   └── <provider>.models.example   # one per provider in 5.3
├── src/<package>/
│   ├── main.py               # builds Settings, FastAPI app, mounts Gradio
│   ├── settings.py           # the only reader of env vars
│   ├── schemas.py            # all shared Pydantic models and enums
│   ├── files.py              # loaders for .models, policy, registry
│   ├── providers/            # one adapter module per provider
│   ├── services/             # section 9.1 functions
│   ├── api.py                # FastAPI routes (thin)
│   ├── ui.py                 # Gradio (thin)
│   ├── planner.py            # MAF planner + retry loop
│   ├── validation.py         # section 13
│   ├── effort.py             # section 11
│   ├── cost.py               # section 14
│   ├── template_check.py     # section 16.3.5: verify_template and the verify-template CLI
│   ├── spec.py               # build_spec, load_spec, dump_spec, schema export, render_tool_stub
│   ├── generator.py          # section 16.4 (copy template, write spec, tool stubs; no LLM) and 16.6 (run)
│   ├── publisher.py          # section 16.5
│   └── contract.py           # PROJECT_CONTRACT text and rendering (section 16.2)
├── templates/                # section 16.3: one hand-written, verified template per framework (committed)
│   ├── maf/
│   └── strands/
├── contract_tests/           # section 16.3: black-box tests run against templates
│   ├── specs/                # four valid example specs + invalid fixtures (single source of expected behavior)
│   ├── maf/
│   └── strands/
├── tests/
└── docs/                     # section 21
```

---

## 19. Errors and logging

- Standard `logging`, level from `LOG_LEVEL`; JSON format when `APP_ENV` is `staging`/`prod`, readable format otherwise (A3). No `print` in library code.
- Typed exceptions only where callers branch: `ConfigError`, `ProviderError`, `UnsupportedProviderError`, `PlanValidationError`, `PublishError`. Entry points convert them to one clear message (HTTP error or UI message).
- Never log secrets or full prompts at INFO. In `prod`, error responses omit internals.
- Every user-facing error says what happened, which input or file is involved, and how to fix it.

---

## 20. Quality gates (run all; show the output)

### 20.1 Commands (main project, from the repo root)
```
uv sync --locked
uv run python -m compileall src tests
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests
uv run pytest -q
uv run python -c "import <package>"
```
(Confirm each flag with `--help`; do not assume.)

### 20.2 App start smoke test
Start the app through uvicorn with a test `.env` (fake provider credentials; no network calls at startup), request `GET /health` and `GET /openapi.json` (both must succeed), and `GET <UI_MOUNT_PATH>` (must return 200), then stop the server.

### 20.3 Template and generation gates (for **each** framework, MAF and Strands)
1. **Template gate:** run `verify-template` (the full `verify_template`, section 16.3) on `templates/<framework>/` against the real framework. It must pass every check.
2. **Generation gate:** for each of the four example plans (single agent, orchestrator with workers, pipeline, parallel with merge), generate a project with fake model metadata (no LLM, no network) into a temp directory, then inside it run: `uv sync --locked`, `uv run python -m compileall .`, `uv run python run.py --spec <spec file> --validate-only`, and, in-process with a patched `providers.make_model` that returns a fake model, `run_topology` and `evaluate` with a fake judge. Both JSON files must be written separately and validate against their models.
3. Confirm that the generated tree differs from the template only by the spec file and the tool stubs.

### 20.4 Required tests (no network, no real keys)
- Settings: aggregated error for missing/invalid variables; secrets never in error text; `.env.example` and docs in sync.
- Loaders: valid files and each error case.
- Discovery: eligible/unclassified/stale; non-listing provider; empty eligible; listing failure raises (no silent fallback).
- Effort: `low`, `high`, `medium` rules; no-eligible-model error; mixed provider case; code-assigned models override planner output for `low`/`high`.
- Validator: every rule, pass and fail.
- Cost: known prices, null prices (partial), mixed currencies, eval-cost estimate.
- Planner: retry loop with a fake MAF chat client (build with the MAF extension points; verify) that fails then succeeds, and one that never succeeds.
- Repo naming: sanitize cases, timestamp format and timezone, length limit, empty name rejected. (Inject the clock; do not use real time in tests.)
- Publisher: GitHub calls with a mocked transport (no network); verify no token in remote URL, `.git/config` or logs; staged file list excludes `.env` and `runs/`.
- Spec: `build_spec` from a plan; `dump_spec` then `load_spec` round-trips for YAML and JSON; invalid specs (unknown key, wrong type such as a bare `no`, missing field, unsupported `spec_version`) fail with a field-path message; the exported schema matches the models; the shared fixture specs behave as expected in the main app.
- Generator: output equals the template plus the spec file plus tool stubs and nothing else; the template directory is never modified; **no LLM client is called** (use a client that fails the test if invoked); a missing template, a `spec_version` mismatch and an unsupported provider each fail with a clear message; `render_tool_stub` handles each supported schema type and rejects unsupported ones; stubs compile and pass `mypy --strict`; `generate_from_spec` rejects an invalid or ineligible spec.
- Run: `run_project` builds the subprocess environment with only the needed credentials, never writes them to disk, and redacts them in logs (use a fake subprocess runner).
- `verify_template`: rejects (one test each) a disallowed path, a disallowed dependency, a hallucinated import, a function over the line limit, a forbidden literal, example-spec content in the code, duplicated code, a `.gitignore` missing a required entry, a `.env.example` that does not match `Settings`, and a failing contract test; reports all failures at once; writes the manifest only on a fully passing run; the app refuses a template without a manifest.
- API: each route with a fake service; OpenAPI builds; routes documented.
- Telemetry/eval: both JSON files written separately, parse against models, contain no secrets, respect `OTEL_CAPTURE_CONTENT`.
- Optional live tests only when an explicit env flag is set; skipped otherwise.

### 20.5 Duplication and hard-code checks
Run a duplicate-code detector (whichever is installable via `uv`) and fix findings. Grep `src/` for literals that should be settings (model-like IDs, URLs, numeric timeouts, file names) and for the string `pip`; there must be none.

---

## 21. Documentation (`docs/`): detailed and clear, one self-contained Markdown file per document

Each file has a table of contents, is understandable alone, and states each fact once (link instead of repeating). Every command shown must have been run. No placeholders left behind.

| File | Content |
|------|---------|
| `docs/README.md` | What it is, a 10-line quick start with `uv`, index of all docs |
| `docs/USER_GUIDE.md` | Step-by-step UI walkthrough: inputs, effort, plan review and edits, framework question, generate, publish to GitHub, evaluate; troubleshooting table |
| `docs/CONFIGURATION.md` | Every `.env` variable, formats of `.models`, policy, tool registry, planner prompt; provider credential setup for all five providers (sync-tested with `Settings`) |
| `docs/SPEC_FORMAT.md` | The spec file: why YAML (and how JSON is accepted), every field with an annotated YAML and JSON example, validation rules and typical error messages, how to edit a spec by hand and run it with `--spec`, version policy |
| `docs/API_REFERENCE.md` | Every route with request/response shapes and examples (sync-tested against the app's routes) |
| `docs/ARCHITECTURE.md` | Components, Mermaid data-flow diagram, module map, decisions with reasons (Gradio vs Streamlit, verified template plus spec file instead of per-project code generation, dependency isolation), how to add a provider and a framework |
| `docs/MODEL_SELECTION.md` | Tiers, rank, complexity, **effort rules**, cheapest-adequate rule, planner-model rule, worked examples with fake model names, calibration via logged usage |
| `docs/FRAMEWORKS.md` | MAF vs Strands templates: what each contains, topology mapping, supported providers (from each manifest) and any provider left out with the reason, known differences; how a template is written, verified and updated |
| `docs/EVALUATION.md` | Eval cases, evaluators, judge model, the two JSON files with annotated examples of both formats, how to read pass rate, cost warning |
| `docs/DEVELOPER_GUIDE.md` | Setup with uv, running gates, testing approach, how to add a tool/provider/framework, how KISS, DRY and no-hard-coding are checked |
| `docs/DECISIONS.md` | Section 3 table, section 4 assumptions with confirmation status, and every question asked/answered with date and rationale |

Writing standard: short sentences, concrete examples, commands in code blocks, no marketing language.

---

## 22. Out of scope

Authentication/multi-user, databases, a plugin framework, price scraping, fine-tuning, streaming agent-run UIs, Docker/deployment, Foundry-hosted or other cloud-hosted evaluators, .NET, providers other than section 5.3, and auto-pushing to GitHub without confirmation, and any automated LLM generation of template code.

---

## 23. Build order (do in this order; run the gates after each step)

1. `uv init`; add dependencies (verify names by searching or reading docs; resolve versions by installing, never from memory); add dev tools; create the layout; `.gitignore`, `.env.example`.
2. `settings.py`, `schemas.py`, `files.py` + tests.
3. `providers/` adapters (fakes for tests) + `discovery.py` + tests.
4. `effort.py`, `validation.py`, `cost.py` + tests.
5. `planner.py` (MAF) with fake-client tests; the planner tools call services.
6. `services/` (all section 9.1 functions) + tests.
7. `spec.py` (models, loader, dumper, schema export, tool-stub renderer) with tests and the shared fixture specs in `contract_tests/specs/`; then `contract.py` and `template_check.py` (`verify-template`).
8. Write the MAF template, then the Strands template, by hand following section 16.3 (search docs, resolve dependencies with `uv`, run the contract tests); run `verify-template` until each passes, then `--write-manifest`; then `generator.py` (copy, spec, stubs, run) and the generation gate for both frameworks.
9. `publisher.py` + mocked-transport tests.
10. `api.py` (FastAPI) + tests; `ui.py` (Gradio) + `main.py` mounting; app start smoke test.
11. `docs/` files and sync tests.
12. Run **every** gate in section 20; fix until clean; run the duplication/hard-code checks.
13. Write the final report.

---

## 24. Final report format

Provide: (a) resolved dependency versions (from `uv.lock`), (b) the exact output of every gate command (section 20), including both generated-output gates, (c) the file tree, (d) each question you asked and its answer, (e) the section 4 assumptions and whether the user confirmed them, (f) anything you could not verify and why, (g) exact commands to start the app (`uv run ...`), generate, publish and evaluate. If any gate failed or was skipped, say so first.

---

## Appendix A: Verified references (verify again in the installed version; do not trust blindly)

Research summary (from official docs and package pages at time of writing):

- **MAF repo:** https://github.com/microsoft/agent-framework (Python and .NET). Core package `agent-framework-core`; provider packages are separate (for example OpenAI is a separate package). Chat clients can read env vars but constructor arguments override them. Reported env names include `OPENAI_API_KEY`, `FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_MODEL`, `AZURE_OPENAI_*`.
- **MAF model providers page (Python):** https://learn.microsoft.com/en-us/agent-framework/integrations/by-component/model-providers/?pivots=programming-language-python lists chat clients for Azure OpenAI, OpenAI, Microsoft Foundry, Anthropic (reachable via Anthropic, Foundry, Amazon Bedrock or Vertex AI), Amazon Bedrock, Google Gemini (Gemini API or Vertex AI), Ollama, and others. Use this to decide how each of this app's five providers maps to a MAF client, and what is not supported.
- **MAF evaluation:** https://learn.microsoft.com/agent-framework/agents/evaluation says the Python evaluation framework is part of the core package and reports `evaluate_agent`, `evaluate_workflow`, `EvalItem`, `EvalResults`, `LocalEvaluator`, and an `Evaluator` protocol; Foundry-hosted evaluators (`FoundryEvals`) are a separate, cloud-based option (out of scope here).
- **MAF observability:** MAF integrates with OpenTelemetry natively (a tutorial reports `agent_framework.observability` with `get_tracer` and `get_meter`; confirm in official docs before use).
- **`.env` loading:** this project loads `.env` through `Settings` and passes values explicitly to clients; do not rely on a framework auto-loading it.
- **Strands Agents:** https://github.com/strands-agents and https://strandsagents.com (Python SDK package `strands-agents`). Model providers exist for Amazon Bedrock, Anthropic, OpenAI and others (confirm the exact class names and constructor arguments, and whether Vertex AI or Foundry are supported). The default model provider is reported to be Bedrock, which is why this prompt forbids relying on defaults.
- **Strands Evals:** https://pypi.org/project/strands-agents-evals/ (package `strands-agents-evals`, console script `strands-evals`, Python 3.10+). Reported API: `Case`, `Experiment`, `run_evaluations`, evaluators `OutputEvaluator`, `TrajectoryEvaluator`, `HelpfulnessEvaluator`, `GoalSuccessRateEvaluator`; trace-based evaluation uses `StrandsEvalsTelemetry().setup_in_memory_exporter()` and `StrandsInMemorySessionMapper`; experiments serialize to JSON; some LLM-judge evaluators have their own default judge model, so pass one explicitly.
- **MAF agents and tools (reported):** an agent is built from a chat client plus instructions and tools; tools are plain Python functions with type hints and docstrings; evaluation uses local evaluators only in this project.
- **Strands agents and tools (reported):** an `Agent` class in the `strands` package takes a model object, a system prompt and tools exposed through the framework's tool decorator; multi-agent patterns include agents-as-tools and graph/swarm constructs; model provider classes take explicit client arguments and a model id.
- **uv:** https://docs.astral.sh/uv/ (commands in section 1.7).
- **Gradio and FastAPI:** official docs for mounting Gradio into FastAPI.
- **GitHub REST API:** official docs for creating a repository for the authenticated user vs. an organization, and repository naming rules and limits.

When any reference above conflicts with the installed package, the installed package wins; record the difference in `docs/DECISIONS.md`.

## Appendix B: "Do not" checklist (re-read before the final report)

- Do not use `pip` anywhere. Do not create `requirements.txt`.
- Do not type a model ID, price, URL, port, path or file name as a literal in `src/`.
- Do not rely on a framework's default model or provider.
- Do not put a token in a URL, a file, a log, a span or an error message.
- Do not copy logic between routes, UI handlers and the planner's tools; call the service function.
- The only framework code in the main repo is the verified templates (`templates/`) and the contract tests. Do not keep any other copy of template logic.
- Never call an LLM to write code. LLM calls in the application happen only in the planner and, inside a generated project, at run or evaluate time.
- Never edit template files during generation; the only additions are the spec file and tool stubs.
- Do not accept a template that has not passed `verify_template`; never write a partial or failing template to `templates/`.
- Do not add Strands to the main app's dependencies.
- Do not silently fall back when the list API fails.
- Do not push to GitHub or run paid evaluation without explicit user confirmation.
- Do not claim a gate passed without having run it.
- Do not ask more than one question at a time.
