# Configuration

## Contents
1. [How configuration works](#how-configuration-works)
2. [Variable reference](#variable-reference)
3. [Provider credentials](#provider-credentials)
4. [The `.models` files](#the-models-files)
5. [The policy file](#the-policy-file)
6. [The tool registry](#the-tool-registry)
7. [The planner prompt](#the-planner-prompt)
8. [Extra evaluation cases](#extra-evaluation-cases)
9. [Variables a generated project reads](#variables-a-generated-project-reads)

## How configuration works

All settings come from a `.env` file in the folder where you start the app (or from the process
environment). Copy `.env.example` to `.env` and fill it in:

```
cp .env.example .env
```

The app reads the settings once at start. If anything is wrong it exits with code 2 and prints one
message that lists every problem (which variable, what is wrong), and it never prints a secret.
Empty values count as "not set".

## Variable reference

"Required" means the app will not start without it. A variable that is not required may still be
needed for one feature (for example the `GITHUB_*` variables to publish).

| Variable | Required | Meaning |
|---|---|---|
| `APP_ENV` | yes | Deployment stage: local, dev, staging or prod (JSON logs in staging and prod) |
| `API_HOST` | yes | Address the server listens on |
| `API_PORT` | yes | Port the server listens on |
| `UI_MOUNT_PATH` | yes | URL path where the web UI is mounted |
| `LOG_LEVEL` | yes | Logging level: DEBUG, INFO, WARNING, ERROR or CRITICAL |
| `STATE_DIR` | yes | Folder where plan state (one JSON file per plan) is stored |
| `OUTPUT_DIR` | yes | Folder where generated projects are written |
| `MODELS_DIR` | yes | Folder with one <provider>.models file per provider |
| `TEMPLATES_DIR` | yes | Folder with one verified template per framework |
| `CONTRACT_TESTS_DIR` | yes | Folder with the fixture specs and the per-framework contract tests (example value: `contract_tests`) |
| `SPEC_FILENAME` | yes | File name of the spec written into a generated project |
| `SPEC_FORMAT` | yes | Format the app writes the spec in: yaml or json |
| `POLICY_PATH` | yes | Policy file (tiers, effort rules, dependency allow-lists) |
| `TOOLS_REGISTRY_PATH` | yes | Tool registry file |
| `PLANNER_PROMPT_PATH` | yes | Planner system prompt text file |
| `DEFAULT_PROVIDERS` | yes | Comma-separated providers pre-selected in the UI |
| `DEFAULT_EFFORT` | yes | Effort pre-selected in the UI: low, medium or high (example value: `medium`) |
| `PLAN_MAX_RETRIES` | yes | How many times the planner may re-plan after a validation failure |
| `LIST_MODELS_TIMEOUT_SECONDS` | yes | Timeout in seconds for a provider's list-models call |
| `REQUEST_TIMEOUT_SECONDS` | yes | Timeout in seconds for each model call |
| `MODELS_CACHE_TTL_SECONDS` | yes | How long a provider's model list is cached, in seconds |
| `AGENT_MAX_REQUESTS` | yes | Maximum model requests in one run of a generated project |
| `DEFAULT_MAX_OUTPUT_TOKENS` | no | Optional output token limit for agents whose spec leaves it empty (Anthropic needs one) |
| `PLANNER_PROVIDER` | yes | Provider that serves the planner: anthropic, openai, bedrock, foundry or vertex |
| `PLANNER_MODEL_ID` | no | Optional explicit planner model id (must be eligible); empty means the highest-rank model |
| `TEMPLATE_MAX_FILE_LINES` | yes | Largest file size allowed in a template, in lines (example value: `300`) |
| `TEMPLATE_MAX_FUNCTION_LINES` | yes | Largest function size allowed in a template, in lines (example value: `40`) |
| `TEMPLATE_DUPLICATE_MIN_LINES` | yes | Minimum identical lines that count as duplicated code in template checks (example value: `8`) |
| `COMMAND_TIMEOUT_SECONDS` | yes | Timeout in seconds for external commands (uv, git, pytest) run by the app (example value: `600`) |
| `GITHUB_TOKEN` | no | GitHub token allowed to create repositories (only needed to publish) |
| `GITHUB_OWNER` | no | GitHub user or organization that will own the new repository |
| `GITHUB_OWNER_IS_ORG` | no | true if GITHUB_OWNER is an organization, false for a personal account |
| `GITHUB_API_BASE_URL` | yes | Base URL of the GitHub REST API |
| `GITHUB_REPO_VISIBILITY` | yes | Visibility of new repositories: private or public (example value: `private`) |
| `REPO_NAME_SEPARATOR` | no | Text between the project name and the timestamp in the repository name (may be empty) |
| `REPO_TIMESTAMP_FORMAT` | yes | strftime format of the timestamp in the repository name (example value: `%d%m%y%H%M%S`) |
| `TIMESTAMP_TZ` | yes | IANA time zone name used for that timestamp |
| `GIT_AUTHOR_NAME` | no | Author name for the commit pushed to GitHub |
| `GIT_AUTHOR_EMAIL` | no | Author email for the commit pushed to GitHub |
| `GIT_DEFAULT_BRANCH` | yes | Branch name that is pushed |
| `EVAL_MIN_CASES` | yes | Minimum number of evaluation cases in a plan |
| `EVAL_PASS_THRESHOLD` | yes | Score (0 to 1) that counts as a pass, and the minimum pass rate of an evaluation |
| `EVAL_REPETITIONS` | yes | How many times each evaluation case is run |
| `EVAL_CASES_PATH` | no | Optional YAML file with extra evaluation cases added to every new plan |
| `EVAL_JUDGE_PROVIDER` | no | Optional judge model provider; set together with EVAL_JUDGE_MODEL_ID |
| `EVAL_JUDGE_MODEL_ID` | no | Optional judge model id; empty means the highest-rank eligible model |
| `RUNS_DIRNAME` | yes | Folder name for run outputs inside a generated project |
| `EVAL_RESULTS_FILENAME` | yes | File name of the evaluation results JSON |
| `OTEL_TRACES_FILENAME` | yes | File name of the OpenTelemetry traces JSON |
| `OTEL_CAPTURE_CONTENT` | yes | true or false: include prompt and completion text in the traces |
| `ANTHROPIC_API_KEY` | no | Anthropic API key |
| `ANTHROPIC_BASE_URL` | no | Optional Anthropic API base URL |
| `OPENAI_API_KEY` | no | OpenAI API key |
| `OPENAI_BASE_URL` | no | Optional OpenAI API base URL |
| `AWS_REGION` | no | AWS region for Amazon Bedrock |
| `AWS_ACCESS_KEY_ID` | no | Optional AWS access key id (empty: use the standard AWS credential chain) |
| `AWS_SECRET_ACCESS_KEY` | no | Optional AWS secret access key |
| `AWS_SESSION_TOKEN` | no | Optional AWS session token |
| `FOUNDRY_PROJECT_ENDPOINT` | no | Microsoft Foundry project endpoint (credentials come from Azure identity) |
| `GOOGLE_CLOUD_PROJECT` | no | Google Cloud project for Vertex AI (credentials: Application Default Credentials) |
| `GOOGLE_CLOUD_LOCATION` | no | Google Cloud location for Vertex AI |

## Provider credentials

Credentials are only checked for the providers in use: `PLANNER_PROVIDER` plus the providers
selected for a plan. The app passes them to the model clients explicitly.

| Provider | Needs | Optional | Notes |
|---|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | `ANTHROPIC_BASE_URL` | |
| `openai` | `OPENAI_API_KEY` | `OPENAI_BASE_URL` | |
| `bedrock` | `AWS_REGION` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | Without keys the standard AWS credential chain is used. `AWS_PROFILE` from your shell is passed on to a generated project that uses Bedrock. |
| `foundry` | `FOUNDRY_PROJECT_ENDPOINT` | | Credentials come from Azure identity (`DefaultAzureCredential`). `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET` and `AZURE_CLIENT_CERTIFICATE_PATH` from your shell are passed on to a generated project that uses Foundry. |
| `vertex` | `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | | Credentials come from Application Default Credentials (for example `gcloud auth application-default login`). `GOOGLE_APPLICATION_CREDENTIALS` from your shell is passed on to a generated project that uses Vertex. |

A generated project's process receives only the credentials of the providers its spec uses. Other
variables of your shell are not passed on.

## The `.models` files

`MODELS_DIR` holds one `<provider>.models` file per provider (YAML content). It lists the models
you allow, with a tier, a rank and prices. The app only offers a model that is in this file AND
offered by the provider's live list (or in this file alone if you switch that provider to
".models only").

```yaml
provider: openai
models:
  - id: 'fake-small-1'          # exact id as the provider's list API returns it
    tier: small                 # a tier name defined in the policy file
    rank: 1                     # higher = stronger; comparable across ALL providers
    context_window: null        # integer or null
    max_output_tokens: null     # integer or null
    input_price_per_mtok: null  # price per million input tokens, or null if unknown
    output_price_per_mtok: null
    currency: USD
    enabled: true
    notes: optional text
```

- Quote ids: a bare `off`, `no` or `yes` is read by YAML as a boolean and the file is rejected.
- Prices of `null` are shown as "unknown" and make cost totals "partial". Never type prices from
  memory: copy them from the provider's official pages.
- `models/*.models.example` are placeholders. `openai.models` and `anthropic.models` contain real
  models read from the providers' official pages on 2026-11-02 (see `docs/DECISIONS.md`); the
  tiers and ranks are judgments you can change. `bedrock.models`, `foundry.models` and
  `vertex.models` contain only a fake model: replace it with what your subscription hosts.
- Prices are standard short-context prices. Batch, cached and long-context prices are not modeled.

## The policy file

`POLICY_PATH` (YAML). Placeholders ship in `config/policy.yaml`; confirm them for your use.

| Key | Meaning |
|---|---|
| `tiers` | Tier names, ordered lowest to highest |
| `complexity_min_tier` | For each complexity (`low`, `medium`, `high`, `critical`) the lowest tier that is adequate |
| `effort_tiers` | Allowed tiers for effort `low` and for effort `high` |
| `forbidden_literal_patterns` | Regular expressions no template code literal may match (URLs, model-id-like strings) |
| `secret_patterns` | Regular expressions for key-like strings that must never appear in committed files |
| `forbidden_tool_patterns` | Regular expressions that flag another package manager (`pip`, `poetry`, `requirements.txt`, ...) anywhere in a template: this project uses uv only |
| `common_dependencies`, `framework_dependencies` | The only packages a template may declare (per framework) |
| `required_gitignore_entries` | Entries every template `.gitignore` must contain |

Every tier used must exist, every complexity must be mapped, both effort lists must be non-empty
and every pattern (all three kinds) must compile.

## The tool registry

`TOOLS_REGISTRY_PATH` (YAML). The planner may only use tools listed here (or propose new ones
that you approve). `config/tools.registry` ships empty; `config/tools.registry.example` shows the
format.

```yaml
tools:
  - name: lookup_order            # unique snake_case
    description: What the tool does.
    input_schema: {type: object, properties: {order_id: {type: string}}, required: [order_id]}
    implementation: "package.module:function"   # must be importable
```

## The planner prompt

`PLANNER_PROMPT_PATH` is a plain text file with the planner's instructions. It has no placeholders
and must not contain model names, prices or tool names: the app appends one generated context block
(eligible models, tier policy, effort rule, tool registry, your job description) to every request.

## Extra evaluation cases

`EVAL_CASES_PATH` is optional. It is a YAML list shaped like `eval_cases` in the spec file (see
`docs/SPEC_FORMAT.md`). The cases are shown to the planner, added to every new plan after
planning, and checked by the same validator (their `input` keys must equal the entry agent's
inputs, and names must not clash with the planner's cases).

## Variables a generated project reads

A generated project reads these names (the app passes them in the process environment when it runs
the project for you; for manual runs put them in the project's own `.env`): `SPEC_PATH`,
`REQUEST_TIMEOUT_SECONDS`, `AGENT_MAX_REQUESTS`, `DEFAULT_MAX_OUTPUT_TOKENS`, `EVAL_REPETITIONS`,
`EVAL_PASS_THRESHOLD`, `EVAL_JUDGE_PROVIDER`, `EVAL_JUDGE_MODEL_ID`, `RUNS_DIRNAME`,
`EVAL_RESULTS_FILENAME`, `OTEL_TRACES_FILENAME`, `OTEL_CAPTURE_CONTENT`, plus the credential
variables above.
