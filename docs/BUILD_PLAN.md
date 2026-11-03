# Build plan: remaining work (steps 8 to 13)

> **Status (2026-11-03): all 13 steps are done.** Steps 8 to 13 were completed in session 2; the details,
> verified facts and decisions are in [DECISIONS.md](DECISIONS.md), and the user-facing documentation is in the other files of this
> folder. This file is kept as the plan that was followed and for the lessons learned (section 4). The
> text below is unchanged history.

Written on 2026-11-02 at the end of session 1, so a new session can continue without this conversation.
**The authority is `prompt.md`.** This file does not replace it. It records what is done, the facts already verified, the mistakes to avoid, and a concrete plan for the rest. If this file and `prompt.md` disagree, stop and ask one question.

## Contents
1. [How to resume](#1-how-to-resume)
2. [Rules that cannot be broken](#2-rules-that-cannot-be-broken)
3. [Current state](#3-current-state)
4. [Lessons learned (avoid repeating these)](#4-lessons-learned-avoid-repeating-these)
5. [Step 8: templates, generator, run](#5-step-8-templates-generator-run)
6. [Step 9: publisher](#6-step-9-publisher)
7. [Step 10: API, UI, main, smoke test](#7-step-10-api-ui-main-smoke-test)
8. [Step 11: docs](#8-step-11-docs)
9. [Steps 12 and 13: gates and final report](#9-steps-12-and-13-gates-and-final-report)
10. [Open decisions and questions](#10-open-decisions-and-questions)
11. [If you get stuck](#11-if-you-get-stuck)

## 1. How to resume

Open the project folder `d:\CarryCase\Venkatesh\Python\code-gen-e2e`. Then, in this order:
1. Read `prompt.md` fully (it is long: sections 16 and 17 matter most for step 8).
2. Read `docs/DECISIONS.md` (assumptions, user decisions, per-step notes, the "Resume point").
3. Read this file.
4. Run the gates in section 3 and confirm they are green before changing anything. If they are not green, fix that first and say so.
5. Tell the user which step you are starting and what you will verify first. Then work in small verified pieces.

## 2. Rules that cannot be broken

Full text is in `prompt.md` sections 0, 1 and Appendix B. The ones most likely to be violated:
- **Never guess a package name, API name, parameter, model id, price or CLI flag.** Verify in the installed package (`uv run python -c "import x; help(x)"`, `inspect.signature`) or on the web. Record what you verified in `docs/DECISIONS.md`.
- **uv only.** Never `pip`, `requirements.txt`, `poetry`, `virtualenv`. Check flags with `uv <cmd> --help`.
- **Every MAF agent is the plain `agent_framework.Agent` class** (chain `Agent -> RawAgent -> BaseAgent`). Only the `client` argument changes per provider. No custom agent subclasses. (User rule.)
- **No LLM ever writes code.** Generation = copy a verified template + write the spec file + render tool stubs.
- **No hard-coding** of URLs, model ids, prices, ports, paths, file names, timeouts, prompts in `src/` or in template code. They come from `Settings`, the `.models` files, the policy file, the registry or the spec. Fake ids in tests only (`fake-small-1`).
- **KISS limits:** file at most 300 lines, function at most 40 lines (checked by a script, see section 4). **DRY:** one home per fact; routes, UI, CLI and planner tools call the same service functions.
- **Secrets** never in logs, errors, spans, files, URLs or git.
- **Ask at most ONE question at a time**, with a recommended answer. Record each question and answer in `docs/DECISIONS.md`.
- **Never claim a gate passed without running it.** If a check could not run, say exactly what and why.
- **Never accept a template that has not passed `verify-template`.** Never write the manifest by hand.
- **No push to GitHub and no paid evaluation or run without explicit user confirmation.**

## 3. Current state

Steps 1 to 7 are done. Nothing is committed to git (only `git init` was run). All gates were green at the end of session 1: **176 tests passed**, ruff clean, `mypy --strict src tests` clean, size check clean.

### Gate commands (run from the repo root; prompt.md section 20.1)
```
uv sync --locked
uv run python -m compileall -q src tests
uv run ruff format -q . ; uv run ruff check --fix -q .
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests
uv run pytest -q
uv run python -c "import adaptive_planner"
```
Size check (KISS):
```
uv run python -I -c "import pathlib,sys; sys.path.insert(0,'src'); from adaptive_planner.codechecks import size_violations as s; v=s(sorted(pathlib.Path('src').rglob('*.py')),300,40); print('\n'.join(v) or 'size check clean')"
```

### Module map (`src/adaptive_planner/`)
| Module | What it holds |
|---|---|
| `settings.py` | The only reader of env vars. `Settings`, `load_settings()` (one aggregated `ConfigError`), `require_fields`, `require_publish_settings`, `missing_fields` |
| `schemas.py` | Every shared model and enum (`Plan`, `ProjectSpec`, `AgentSpec`, `ModelInfo`, `EvalReport`, `OtelDump`, `CostReport`, `TemplateReport`, `ProviderStatus`, `DiscoveryResult`, `PlanRequest`, ...), `export_json_schemas()` |
| `files.py` | Loaders: `load_policy`, `load_models_file`, `load_tool_registry`, `load_eval_cases`, `format_errors` |
| `errors.py` | `ConfigError`, `ProviderError`, `UnsupportedProviderError`, `PlanValidationError`, `PublishError`, `PlanNotFoundError` |
| `providers/` | One adapter per provider (`Adapter`: `supports_listing`, `required_settings`, `credential_settings`, `list_model_ids`, `make_maf_chat_client`), `ADAPTERS`, `validate_credentials` |
| `discovery.py` | `discover_models` (API list intersected with `.models`; cache; explicit `models_only` toggle) |
| `effort.py`, `validation*.py`, `cost.py` | Deterministic effort rules, the single validator (`validate`, `has_errors`), cost math |
| `draft.py`, `planner.py`, `planner_context.py` | The MAF planner (flat `PlanDraft` output, retry loop, tools, context block) |
| `services/` | `create_plan`, `replan`, `validate_plan`, `update_plan`, `estimate_cost`, `estimate_eval_cost`, `get_provider_status`, `list_tools`, `discover_models`, `verify_template`; plan state in `services/state.py` |
| `spec.py`, `tool_stub.py` | `build_spec`, `parse_spec`, `load_spec`, `dump_spec`, `spec_text`, `schema_text`, `write_schema_files`, `render_tool_stub` |
| `contract.py`, `manifest.py` | The machine-readable template contract; `TemplateManifest`, `read_manifest`, `write_manifest` |
| `template_check.py`, `template_static.py`, `template_runtime.py`, `template_spec_content.py` | `verify-template` (console script `verify-template --framework <maf\|strands> [--write-manifest]`) |
| `commands.py`, `codechecks.py` | The one command runner (`run_command`, `Runner`, `tail`); AST helpers |

Other facts:
- `pyproject.toml` still has the `uv init` stub entry point `adaptive-planner = "adaptive_planner:main"` and `__init__.py` still has the stub `main()`. Replace both in step 10.
- Tests use shared helpers in `tests/factories.py`, `tests/fakes.py` (`FakeChatClient`), `tests/template_factory.py` (synthetic template and `ScriptedRunner`), `tests/conftest.py` (`make_settings`).
- Shared fixture specs and expectations: `contract_tests/specs/` (four valid, eight invalid, `expectations.yaml`); `contract_tests/spec.schema.json` is generated by `spec.schema_text()` and checked by a test. Empty directories `contract_tests/maf/` and `contract_tests/strands/` and `templates/maf/`, `templates/strands/` are waiting for step 8.
- Config: `config/policy.yaml` (placeholder tiers small/medium/large, dependency lists, `forbidden_literal_patterns`, `secret_patterns`), `config/planner_prompt.txt`, `config/tools.registry` (empty). Models: real `models/openai.models` and `models/anthropic.models`; fake-only `bedrock`, `foundry`, `vertex`.
- There is no `.env` file. Settings are built from kwargs in tests. A real run needs the user to create `.env` from `.env.example`.

### Verified facts about the installed packages (re-verify if versions change)
Resolved versions are in `uv.lock`: `agent-framework-core` 1.24.0, `-openai` 1.18.0, `-foundry` 1.16.0, `-anthropic`/`-bedrock`/`-gemini` 1.0.0b261030 (pre-release, accepted), gradio 6.31.0, fastapi 0.162.0, pydantic 2.14.x.
- `agent_framework.Agent(client, instructions=None, *, name=..., tools=..., default_options=..., ...)`.
- Structured output: `await agent.run(messages, options={"response_format": Model})`, parsed object is `response.value`. A fake client subclasses `BaseChatClient` and implements `_inner_get_response(*, messages, stream, options, **kwargs)`.
- Tools: `@agent_framework.tool` on plain functions. MAF validates arguments against the schema first, and passes nested-model arguments to the function as **plain dicts**, so re-validate them.
- Client classes and constructor arguments: openai `agent_framework.openai.OpenAIChatClient(model, api_key, base_url)`; anthropic `agent_framework.anthropic.AnthropicClient(api_key, model, base_url)`; vertex `agent_framework.gemini.GeminiChatClient(vertexai=True, project, location, credentials, model)`; bedrock `agent_framework.amazon.BedrockChatClient(region, model, access_key, secret_key, session_token)`; foundry `agent_framework.foundry.FoundryChatClient(project_endpoint, model, credential)`. All build offline with fake credentials.
- Names present in `agent_framework` (exist; **signatures not yet read**): `EvalItem`, `EvalItemResult`, `EvalResults`, `EvalScoreResult`, `EvalNotPassedError`, `Evaluator`, `LocalEvaluator`, `AgentEvalConverter`. **Not yet verified:** `evaluate_agent`, `evaluate_workflow`, and everything in `agent_framework.observability`.
- **Nothing about Strands has been verified yet.** It is not installed in the main env (and must not be added there).
- No model call has ever been made against a real provider (no credentials were available).

## 4. Lessons learned (avoid repeating these)

- **Write files with the Write and Edit tools.** Python or shell heredocs that contain backslash escapes such as `\n` were silently turned into real newlines and broke string literals. Multi-file shell commands also failed on quoting. Plain scripted replacements are fine only when the text has no backslashes.
- **`ruff format` reshapes lines.** A scripted `str.replace` can silently not match after formatting and leave a change half-applied. After a scripted edit, `grep` to confirm it applied, and use `assert old in text` in the script.
- **Never overwrite a file in a script before the new content is safely built.** One script emptied `validation.py` when it failed midway; it had to be rebuilt from the conversation. Write new content to a variable first, then write it.
- **mypy gate is `mypy --strict src tests` together.** Running it on `tests` alone gives a flood of false "missing stubs" errors.
- **Windows paths:** Git Bash `/tmp` is not the Python `/tmp`. Use `tempfile` or pytest `tmp_path`.
- **YAML pitfalls are real:** bare `off`, `no`, `yes` become booleans (quote model ids and strings); a `?` inside an unquoted flow mapping is a parse error. The strict loader catches these. Dump uses block scalars and quotes risky strings.
- Never run `uv add` for packages without checking they resolve; versions come from the lock file, never from memory.
- When a test passes on the first try, check it is not vacuous (assert specific messages, not just "no exception").
- The model-file values for OpenAI and Anthropic were fetched by an agent, not read directly; the OpenAI ids have no second source.

## 5. Step 8: templates, generator, run

Goal: `templates/maf/` and `templates/strands/` that pass `verify-template` for real, then `generator.py`, then the generation gate for both. Keep each piece small, verify it, and record facts in `docs/DECISIONS.md`.

### 8.0 Verify before writing any template code
Record each answer in `docs/DECISIONS.md` ("verified" or "could not verify").
1. MAF evaluation: read `inspect.signature`/docs for `EvalItem`, `EvalResults`, `LocalEvaluator`, `Evaluator`, `evaluate_agent`, `evaluate_workflow`, and how to build a local LLM-judge evaluator on an **explicit judge model** and a tool-trajectory check. Official page: https://learn.microsoft.com/agent-framework/agents/evaluation . Local evaluators only. Never Foundry-hosted evaluators.
2. MAF observability: `agent_framework.observability` (`get_tracer`, ...), how to enable it, how to include or exclude prompt and completion text (sensitive-data flag), how to set an attribute for the case name.
3. MAF workflows or orchestrations: use a MAF-native primitive only if verified to exist; otherwise plain async code (`asyncio.gather` etc.).
4. Strands (separate uv env, its own `pyproject.toml`): package names and versions via `uv` resolution; `Agent` signature; model classes and constructor arguments for each provider (anthropic, openai, bedrock; and whether foundry and vertex exist); agents-as-tools; graph or parallel primitives; `strands-agents-evals` API (`Case`, `Experiment`, evaluators, `StrandsEvalsTelemetry`, `run_evaluations`), and how to pass an explicit judge model. Docs: https://strandsagents.com and https://pypi.org/project/strands-agents-evals/ .
5. OpenTelemetry: in-memory span exporter, installing it once before agents are built, clearing per case.
6. Python version both frameworks support (the main env uses 3.12; each template has its own `.python-version`).
7. Supported-provider coverage per framework (the honest rule, prompt 16.3.1): implement a provider only if its constructor is verified; otherwise leave it out, raise `UnsupportedProviderError`, and record it in `docs/FRAMEWORKS.md`.

### 8.1 MAF template (`templates/maf/`)
Follow prompt.md 16.2, 16.3.1 to 16.3.3 exactly. Layout and function names are binding (`contract.py` is the machine form; `uv run python -c "from adaptive_planner.contract import render_contract; print(render_contract())"` prints it):
```
templates/maf/
  README.md  pyproject.toml  uv.lock  .python-version  .gitignore  .env.example
  src/<pkg>/{__init__,settings,spec_model,tool_loader,providers,agents,telemetry,evaluation}.py
  tools/__init__.py   (empty)
  run.py  eval.py  tests/
```
(`template.yaml` is written only by `verify-template --write-manifest`.)

Binding functions: `settings.load_settings()`, `settings.require_credentials(settings, providers)`, `spec_model.load_spec(path)` and the model `ProjectSpec`, `tool_loader.resolve_tools(spec)`, `providers.make_model(settings, provider, model_id)`, `providers.supported_providers()`, `agents.build_agent(spec, settings, tools)`, `agents.run_topology(spec, user_input)`, `telemetry.capture_spans(...)`, `telemetry.dump_spans(...)`, `evaluation.evaluate(spec, cases)`, `evaluation.write_eval_report(report, path)`.

Requirements:
- **Standalone.** The template cannot import `adaptive_planner`. `spec_model.ProjectSpec` must have **exactly** the JSON Schema in `contract_tests/spec.schema.json` (checked by `verify-template`); simplest is to copy the models field for field, including class names.
- **Spec-agnostic.** No prompt, agent name, model id, URL, price or limit literal in code. `verify-template` greps for forbidden patterns and for text from the fixture specs.
- **Dependencies** only from `common_dependencies` + `framework_dependencies.maf` in `config/policy.yaml`, plus dev tools `pytest`, `pytest-asyncio`, `ruff`, `mypy`, `types-pyyaml`. Policy lists are placeholders the user has not yet confirmed. If the template needs a package not in the lists, ask one question; do not silently edit the policy.
- **Settings** (pydantic-settings): every name in `RUNTIME_VARIABLES` (`SPEC_PATH`, `REQUEST_TIMEOUT_SECONDS`, `AGENT_MAX_REQUESTS`, `EVAL_REPETITIONS`, `EVAL_PASS_THRESHOLD`, `EVAL_JUDGE_PROVIDER`, `EVAL_JUDGE_MODEL_ID`, `RUNS_DIRNAME`, `EVAL_RESULTS_FILENAME`, `OTEL_TRACES_FILENAME`, `OTEL_CAPTURE_CONTENT`) plus the credential fields from `contract.credential_variables()` (they equal the main app's `Settings` names). Credentials optional; `require_credentials` raises ONE error listing every missing one, called only for providers the spec uses. `.env.example` keys must equal the Settings fields exactly, with empty values.
- **providers.py:** dispatch table keyed by provider; one small builder per verified provider, credentials from `settings`, passed explicitly; `supported_providers()` derived from the table.
- **agents.py:** one function builds an `Agent` from an `AgentSpec` (plain `agent_framework.Agent`, explicit client from `make_model`; apply `temperature` and `max_output_tokens`; enforce `AGENT_MAX_REQUESTS` and `REQUEST_TIMEOUT_SECONDS`); one function runs the topology. **Topology semantics follow the confirmed A8:**
  - `pipeline`: agents in spec order; the entry agent gets the case input mapping; each next agent gets the previous output text as its single declared input.
  - `orchestrator_worker`: workers are exposed to the orchestrator (`entry_agent`) as tools; each worker tool takes one string argument filled into its single declared input. Build workers once.
  - `parallel`: independent agents (all except `merge_step`) run concurrently with the entry agent's input mapping; the merge agent gets the joined results (labelled by agent name) as its single input.
  - a one-agent spec just runs that agent.
  - Missing placeholder value: an error naming the agent and the key.
  - `user_input` type (my proposal, record it as a decision): `str | Mapping[str, str]`; a plain string fills the entry agent's only input and is an error if it has several.
- **telemetry.py:** install an in-memory OTEL exporter once before agents are created, clear per case, tag spans with the case name, honor `OTEL_CAPTURE_CONTENT`, always strip secrets, write the `OtelDump` JSON (`OTEL_TRACES_FILENAME`).
- **evaluation.py:** local MAF evaluators only; explicit judge model (`EVAL_JUDGE_*`); `output_rubric` uses the rubric with the judge; `tool_trajectory` compares tools actually called to `expected_tools`; ONE function converts native results to the neutral `EvalReport`; write the `EvalReport` JSON (`EVAL_RESULTS_FILENAME`). The two JSON files are separate and validated by their models before writing. The template needs its own copies of the `EvalReport` and `OtelDump` models; their JSON Schemas should match `eval_report.schema.json` and `otel_dump.schema.json` (consider adding that to `verify-template` as an extra check, and record it).
- **run.py / eval.py:** thin; `--spec` or `SPEC_PATH` (neither = clear error); `run.py` options `--spec --input --input-file --otel-out --validate-only`; `--validate-only` loads the spec, checks credentials for the providers used, resolves tools, builds nothing and calls no model; `run.py` prints a warning listing tools whose module has `NOT_IMPLEMENTED = True`; `eval.py` prints a summary and exits non-zero if the pass rate is below `EVAL_PASS_THRESHOLD`.
- **Errors:** invalid config or spec = one clear message naming the field or variable and how to fix it, never a stack trace.
- **`tests/`:** fast tests with fake models (no network): each fixture spec loads, an invalid spec is rejected with a field-path message, `Settings` agrees with `.env.example`, a topology run returns text, `--validate-only` works.
- **KISS:** files at most 300 lines, functions at most 40. Split into more modules if needed (extra `src/<pkg>/*.py` files are allowed by the contract).

### 8.2 Contract tests (`contract_tests/maf/`, then `contract_tests/strands/`)
Black-box tests run by `verify-template` with `uv run --locked python -m pytest contract_tests/<framework>`; the template dir and fixtures come from env vars `TEMPLATE_DIR` and `CONTRACT_SPECS_DIR` (names in `contract.py`). They must use fake models, a fake judge and fake credentials, no network, against **all four valid fixtures and every invalid fixture** per `contract_tests/specs/expectations.yaml` (`valid`, `load_error_path`, `load_error_contains`, `issue_code`; the template must reject the `issue_code` ones through its own validation). Fixtures say `framework: maf`: rewrite that field to the template's framework before loading. Check (prompt 16.3.5 item 9): required modules and signatures exist; every agent gets an explicit model; `make_model` works for every supported provider with fake credentials and no network; each topology produces output; swapping the spec changes the number of agents and prompts with no code change; `run.py --validate-only`, `run.py --input` and `eval.py` work end to end; both JSON files validate against `EvalReport` and `OtelDump` and contain no secrets. For Strands also: no `Agent` is ever created without an explicit model.

### 8.3 Run `verify-template` for real, repeatedly
```
uv run verify-template --framework maf
uv run verify-template --framework maf --write-manifest      # only when everything passes
```
This is the first time the uv-based checks (lock, sync, compileall, ruff, mypy, import resolution, env/schema checks, contract tests, the template's own tests) run for real; expect problems in `verify-template` itself and fix them (add a test for each fix). Fix everything reported, rerun until it passes, then write the manifest. Never hand-write `template.yaml`. Never commit a failing template.

### 8.4 Strands template
Same process in `templates/strands/`, in its own uv environment, after the 8.0 research. Do not add Strands to the main app. Never create a `Strands Agent` without an explicit model. Use Strands Evals with the explicit judge model (evaluators may default to their own judge: override it). `capture_spans` owns exporter installation; do not install a second exporter. Providers not verifiable for Strands are left out and recorded in `docs/FRAMEWORKS.md`; the manifest lists what actually works.

### 8.5 Generator (`generator.py`, plus services)
Order: services after the templates pass.
- `generate_project(settings, plan_id, framework, approved_tools) -> GenerationResult` (prompt 16.4): require a valid plan, a framework and approved proposals; set `plan.framework`; `read_manifest` (fail clearly if missing, wrong `spec_version`, or a provider the plan uses is unsupported); `build_spec` and validate with the plan validator; create `OUTPUT_DIR/<sanitized name>/` and copy the template **byte for byte** (including `uv.lock`, excluding caches and virtual envs); write the spec with `dump_spec` using `SPEC_FILENAME` and `SPEC_FORMAT`; render a stub into `tools/<name>.py` for every tool with `implementation: null`; run the offline checks (`compileall`, the project's own `load_spec`, `run.py --validate-only`) and report each result honestly; **never modify template files**. The output may differ from the template only by the spec file and the stubs (a test asserts it) and no LLM client is called (a test uses a client that fails if invoked).
- `generate_from_spec(settings, spec_text, filename) -> GenerationResult`: parse with `parse_spec`, validate with the same validator (framework comes from the spec), then the same generation path. Reject invalid or ineligible specs.
- Wire validator rule 10: put the template manifest's `supported_providers` into `services/context.py` (`ValidationContext.supported_providers`) when `plan.framework` is set.
- `run_project(settings, plan_id, user_input) -> RunResult` (prompt 16.6): `uv run --project <project dir> python run.py --spec <spec> --input <text>` through `commands.run_command` (argument list, no shell, timeout from settings). Subprocess environment = the `RUNTIME_VARIABLES` plus only the credential variables of the providers the spec uses (`contract.credential_variables()`), **in the process environment, never written to disk**; judge variables follow A6. Save the output under `<project>/<RUNS_DIRNAME>/<uuid4 hex>/`. Redact secrets in logs. Needs a decision for Azure identity and Google ADC credentials (see section 10).
- `run_evaluation(settings, plan_id) -> EvalRunResult` (prompt 17.5): the same subprocess approach with `eval.py`; returns paths of the two JSON files; a low pass rate is a result, not an error.
- Both are paid actions: only after the user confirms the estimated cost (`estimate_cost`, `estimate_eval_cost`).
- Tests (prompt 20.4): output equals template + spec + stubs; template untouched; no LLM client called; missing manifest, `spec_version` mismatch and unsupported provider each fail clearly; subprocess env contains only the needed credentials, nothing is written to disk, logs are redacted (fake runner).

### 8.6 Generation gate (prompt 20.3), for each framework
For each of the four fixture specs (single agent, orchestrator with workers, pipeline, parallel with merge): generate into a temp dir with fake model metadata (no LLM, no network), then inside it run `uv sync --locked`, `uv run python -m compileall .`, `uv run python run.py --spec <spec> --validate-only`; in-process with a patched `providers.make_model` returning a fake model, run `run_topology` and `evaluate` with a fake judge; both JSON files written separately and valid. Confirm the generated tree differs from the template only by the spec and stubs. Show the real output.

### 8.7 Acceptance for step 8
`verify-template` passes for both frameworks and manifests exist; the generator tests and both generation gates pass; all main-repo gates are green; `docs/DECISIONS.md` lists every verified fact, every provider left out, and every decision. Report anything not verified (for example: no real model call was ever made).

## 6. Step 9: publisher

`publisher.py` + mocked-transport tests (prompt 16.5).
- Repo name: pure function `sanitize(project_name) + REPO_NAME_SEPARATOR + timestamp`, where timestamp = `now(TIMESTAMP_TZ).strftime(REPO_TIMESTAMP_FORMAT)`. Inject the clock. Sanitize: lowercase, spaces and unsupported characters to `-`, collapse repeats, trim leading and trailing `-` or `.`; allowed characters letters, digits, `-`, `_`, `.`; empty result is an error; **verify GitHub's name length limit** (search the web) and truncate the name part, never the timestamp. The local folder uses the sanitized base; the timestamp is added at publish time and the UI shows the final name before confirmation.
- Create the repo via httpx: verify the REST endpoints (authenticated user vs organization, chosen by `GITHUB_OWNER_IS_ORG`); visibility from `GITHUB_REPO_VISIBILITY`; do not auto-init.
- Push with the `git` CLI through `commands.run_command` (argument list). Authenticate **without writing the token to disk or into the remote URL** (verify a safe method, for example an HTTP auth header passed on the command line via `git -c`, or an askpass helper; check `.git/config` afterwards in a test). Author from `GIT_AUTHOR_*`, branch from `GIT_DEFAULT_BRANCH`. Never commit `.env`, `runs/`, `.venv`, caches (a test scans the staged file list).
- Failures (repo exists, auth, network) give a clear message and leave the local project intact. Never push without an explicit confirmation. Tests: mocked transport, no token in the remote URL, `.git/config` or logs.

## 7. Step 10: API, UI, main, smoke test

- **`api.py`:** thin FastAPI routes exactly as prompt 9.2, each calling one service function; request and response bodies are models from `schemas.py` (add the missing request and response models there); typed exceptions map to HTTP statuses with short messages (`PlanNotFoundError` 404, `ConfigError`/`PlanValidationError` 4xx, `ProviderError` 502, no stack traces, no secrets; in `prod` omit internals). OpenAPI must build. Add a test that fails if a route is missing from `docs/API_REFERENCE.md`.
- **`ui.py`:** Gradio, mounted with `gradio.mount_gradio_app` (verify the name in the installed version) at `UI_MOUNT_PATH`. Handlers only call service functions. Required components are in prompt section 15 (inputs with provider multi-select and effort, discovery report, editable plan view with inline issues, framework radio with no default, generation result with spec download, publish with exact repo name and explicit confirm, separate Run and Evaluate with cost shown and explicit confirm, Re-plan and Reject, short error messages, never secrets). Generate stays disabled while errors exist.
- **`main.py`:** builds `Settings` once with `load_settings()`; on `ConfigError` prints ONE message listing every problem and exits non-zero, no stack trace; configures logging (JSON when `APP_ENV` is staging or prod); validates credentials of `PLANNER_PROVIDER` plus selected providers; creates `STATE_DIR` and `OUTPUT_DIR`; builds the FastAPI app and mounts Gradio; runs uvicorn with `API_HOST` and `API_PORT`. Replace the `uv init` stub `main` and the `adaptive-planner` script target.
- **Smoke test (prompt 20.2):** start through uvicorn with a test `.env` (fake credentials, no network at startup), request `GET /health`, `GET /openapi.json` and `GET <UI_MOUNT_PATH>` (all succeed), then stop the server.
- Tests: each route with a fake service; OpenAPI builds; `.env`-less start exits with the one-message error.

## 8. Step 11: docs

Files from prompt section 21, each self-contained with a table of contents, every fact stated once (link, do not repeat), every command shown actually run, no placeholders left: `README.md` (replace the stub; `pyproject.toml` points `readme` at `docs/README.md`), `USER_GUIDE.md`, `CONFIGURATION.md` (every `.env` variable, formats of `.models`, policy, registry, planner prompt, credentials for all five providers; add a **sync test with `Settings`**), `SPEC_FORMAT.md`, `API_REFERENCE.md` (sync-tested against the routes), `ARCHITECTURE.md` (Mermaid diagram; why Gradio, why template plus spec, dependency isolation; one-line justification for any added dependency such as pylint and boto3-stubs), `MODEL_SELECTION.md` (tiers, rank, complexity, effort rules including the unknown-price fallback to rank, worked examples with fake names), `FRAMEWORKS.md`, `EVALUATION.md`, `DEVELOPER_GUIDE.md`, `DECISIONS.md` (already exists; keep it current). Things that must be documented because they are easy to miss: A8 input rules, the quoting pitfalls for YAML ids, the cost-tier limits (long-context and batch prices not modeled), the fake-only provider files, `verify-template` and what each check does, `EVAL_CASES_PATH` format.

## 9. Steps 12 and 13: gates and final report

Step 12: run **every** gate in prompt section 20 and show the output: main-project commands (section 3 above), the app start smoke test, template gates and generation gates for each framework, the required tests of section 20.4, the duplication check (`pylint` duplicate-code or equivalent) over `src/`, and a grep of `src/` for literals that should be settings (model-like ids, URLs, numeric timeouts, file names) and for the string `pip`. Fix until clean.

Step 13: write the final report in the exact format of prompt section 24: (a) resolved versions from `uv.lock`, (b) exact output of every gate, (c) file tree, (d) every question asked and its answer, (e) section 4 assumptions and confirmation status (A1 and A8 confirmed; A2 to A7 assumed unless the user has since confirmed), (f) everything not verified and why, (g) exact commands to start, generate, publish and evaluate. If any gate failed or was skipped, say so first.

## 10. Open decisions and questions

Ask at most one at a time, with a recommendation, and record the answer in `docs/DECISIONS.md`.
1. **Azure identity and Google ADC credentials in `run_project`.** Foundry (DefaultAzureCredential) and Vertex (Application Default Credentials) use ambient credentials, not simple variables. Recommendation: pass through a short, documented allow-list of the well-known variables of those mechanisms (verify them in the official docs first) only when the spec uses that provider; document that those providers rely on the user's identity setup.
2. **Policy placeholders** (tier names small/medium/large, effort-to-tier mapping, dependency lists) have not been confirmed by the user. Ask before changing; the policy must contain only package names that actually resolved.
3. **Cross-provider `rank` values** in the `.models` files are my judgment (see `docs/DECISIONS.md`); the user may re-rank.
4. **`user_input` type** for `run_topology` (proposal in 8.1) and the **extra schema-equality checks** for `EvalReport` and `OtelDump` in `verify-template`: record as decisions when made.
5. A2 to A7 in `docs/DECISIONS.md` are still "assumed". Mention them in the final report.
6. Strands may not support Foundry or Vertex; that is an expected limitation to verify and report, not a failure.

## 11. If you get stuck

- Follow `prompt.md` section 0: stop and ask ONE question with a recommended answer rather than choosing silently.
- If a package or API behaves differently from the docs, the installed package wins. Record the difference in `docs/DECISIONS.md`.
- If a gate cannot run (no network, no credentials, missing tool), do not fake it. Say exactly what could not run and why, and continue only with what is verifiable.
- If you must deviate from `prompt.md` (the build order forced one deviation in step 6), record the deviation, the reason, and what remains, in `docs/DECISIONS.md`, and tell the user.
- Keep changes small. Verify each piece before stacking the next. Never leave a half-applied scripted edit: grep to confirm, run the gates.
