# API reference

## Contents
1. [Conventions](#conventions)
2. [Catalog](#catalog)
3. [Plans](#plans)
4. [Projects](#projects)
5. [Files](#files)

## Conventions

The API is served on `API_HOST:API_PORT`. Bodies and responses are JSON unless noted. FastAPI also serves
the OpenAPI document at `/openapi.json` and an interactive page at `/docs`. Every route calls exactly one
service function; the web UI calls the same functions.

Errors are always `{"detail": "<short message>"}`, never a stack trace or a secret:

| Status | When |
|---|---|
| 400 | Bad configuration or input (for example a plan id in the body that differs from the URL, an unknown run file, an unsupported provider) |
| 404 | No plan with that id |
| 422 | The request body does not match its model, or the plan or spec failed validation |
| 502 | A provider call, the run of a generated project, or publishing failed |
| 500 | Anything unexpected (logged on the server; the response is one generic message) |

A `Plan` has: `plan_id`, `project_name`, `providers`, `effort`, `topology`, `topology_justification`,
`agents`, `entry_agent`, `merge_step`, `proposed_tools`, `eval_cases`, `framework` (null until generation)
and `notes`. Agents and evaluation cases have the fields described in [SPEC_FORMAT.md](SPEC_FORMAT.md).

## Catalog

### `GET /health`
Response: `{"status": "ok"}`.

### `GET /providers`
Which providers have a `.models` file and credentials (booleans and variable names only).
Response: `[{"provider": "openai", "enabled": true, "credentials_present": false, "missing_credentials": ["OPENAI_API_KEY"]}]`.

### `POST /models/discover`
Body: `{"providers": ["openai"], "models_only": []}`. `models_only` lists providers for which the
`.models` file is used alone (explicit and off by default). Response: per provider the `eligible` models,
`unclassified` ids (offered, not in the file), `stale` ids (in the file, not offered) and whether the file
alone was used.

### `GET /tools`
The tool registry: `[{"name": "...", "description": "...", "input_schema": {}, "implementation": "pkg.mod:fn"}]`.

## Plans

### `POST /plans`
Body: `{"project_name": "Demo", "system_prompt": "Summarize articles.", "providers": ["openai"], "effort": "medium"}`.
Runs the planner and the validator, saves the plan and returns the `Plan`.

### `POST /plans/{plan_id}/replan`
Body: `{"feedback": "use fewer agents"}`. Returns the new `Plan` (same id).

### `PUT /plans/{plan_id}`
Body: a full `Plan` whose `plan_id` equals the URL. The plan is saved only if it has no errors. Response: the list of
issues, `[{"code": "template.placeholder", "agent": "main", "message": "...", "severity": "error"}]`
(empty when the plan is clean).

### `GET /plans/{plan_id}`
Returns the saved `Plan`.

### `GET /plans/{plan_id}/cost`
Estimated cost of one run: `{"lines": [{"agent": "main", "currency": "USD", "cost": 0.0021}], "totals": {"USD": 0.0021}, "partial": false}`.
`cost` is null for an unknown price; `partial` is true then. Currencies are never added together.

## Projects

### `POST /plans/{plan_id}/generate`
Body: `{"framework": "maf", "approved_tools": ["new_tool"]}`. Copies the verified template, writes the spec and the
stubs, runs the checks. Response: `project_dir`, `spec_file`, `framework`, `stubbed_tools`, `checks`
(`[{"name": "...", "passed": true, "detail": "ok"}]`) and `commands` (what to run next).

### `POST /specs/generate`
Body: `{"spec_text": "<file content>", "filename": "spec.yaml"}`. Validates a user-edited spec and generates from
it. Same response as above.

### `POST /plans/{plan_id}/publish`
Body: `{"repo_name": "demo-031126120000"}`: the exact name the user confirmed. Creates the repository and pushes.
Response: `{"repo_name": "...", "repo_url": "https://github.com/...", "owner": "...", "visibility": "private", "branch": "main"}`.

### `POST /plans/{plan_id}/run`
Body: `{"user_input": "hello"}` (a JSON object as text if the entry agent has several inputs). Makes paid model
calls. Response: `{"run_id": "...", "output": "...", "output_file": "...", "otel_file": "...", "exit_code": 0}`.

### `POST /plans/{plan_id}/evaluate`
Makes paid model calls. Response: `{"run_id": "...", "evaluation_file": "...", "otel_file": "...", "pass_rate": 0.75, "threshold": 0.7, "passed": true}`.
A low pass rate is a result, not an error.

## Files

### `GET /plans/{plan_id}/spec`
The spec file text of the generated project (`text/plain`).

### `GET /plans/{plan_id}/runs/{run_id}/evaluation`
The evaluation results JSON of a run ([EVALUATION.md](EVALUATION.md)).

### `GET /plans/{plan_id}/runs/{run_id}/otel`
The OpenTelemetry traces JSON of the same run.
