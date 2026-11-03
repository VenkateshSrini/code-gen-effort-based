# User guide

## Contents
1. [Before you start](#before-you-start)
2. [Step 1: describe the job](#step-1-describe-the-job)
3. [Step 2: review and edit the plan](#step-2-review-and-edit-the-plan)
4. [Step 3: choose a framework and generate](#step-3-choose-a-framework-and-generate)
5. [Step 4: publish, run, evaluate](#step-4-publish-run-evaluate)
6. [Skipping the planner: upload a spec](#skipping-the-planner-upload-a-spec)
7. [Troubleshooting](#troubleshooting)

## Before you start

1. Fill `.env` ([CONFIGURATION.md](CONFIGURATION.md)): credentials for the providers you use and
   for the planner's provider (`PLANNER_PROVIDER`).
2. Fill the `.models` files for those providers with models your account can use. The
   Bedrock, Foundry and Vertex files ship with a fake model only.
3. Start the app with `uv run adaptive-planner` and open the UI at `UI_MOUNT_PATH`.

Costs: planning calls the planner model. Running and evaluating a generated project call real
models and cost money. The UI always shows an estimate first and asks you to confirm.

## Step 1: describe the job

- **Project name**: becomes the output folder and the GitHub repository name.
- **System prompt**: what the agents should do, in your own words.
- **Providers**: the providers the agents may use. Several providers means a "mixed" plan.
- **Effort**:
  - `low`: cheapest models only; the code picks the model for every agent.
  - `medium` (default): the planner picks the cheapest adequate model per agent.
  - `high`: strongest models only; the code picks the model for every agent.

Click **Create plan**. The **Model discovery report** shows, per provider, the models that are
eligible (in your `.models` file and offered by the provider), the ones offered but not in your file
(never chosen automatically), and the ones in your file but not offered (excluded).

## Step 2: review and edit the plan

The plan shows the topology with its justification, a table of agents (role, complexity, provider,
model, tools, estimated calls and tokens, estimated cost, rationale) and a cost summary. Costs are
always **estimates**; "partial" means some model prices are unknown.

To edit an agent, pick it in **Agent to edit**, change its prompts, estimates or (medium effort only)
model, and click **Apply edits**. You can also approve proposed new tools (the app generates a stub for
each approved tool) and edit the evaluation cases as YAML. Every edit is checked: problems appear
below the form, and **Generate stays disabled while any error remains**. Only a valid plan is saved.

**Re-plan with feedback** asks the planner for a new plan using your feedback. **Reject** discards
the plan.

## Step 3: choose a framework and generate

Choose **Microsoft Agent Framework** or **AWS Strands Agents** (there is no default) and click
**Generate**. The app copies the verified template, writes the spec file, writes a stub for each
approved new tool and runs two cheap checks (the code compiles; the spec loads, credentials are set
and tools resolve). It shows the output path, the spec file (with a download link), each check's result
and the exact commands to run the project by hand. The first check run creates the project's own
virtual environment, which takes a while.

If a provider in your plan is not supported by the chosen framework (Strands does not support
Foundry), generation stops with a message naming the agent, provider and framework.

## Step 4: publish, run, evaluate

- **Publish to GitHub**: the exact repository name is shown (project name, separator, timestamp). Tick the
  confirmation and click **Publish**. The repository is created and the project pushed. Needs the
  `GITHUB_*` and `GIT_AUTHOR_*` variables. `.env` files, run outputs and virtual environments are never
  pushed. The app never publishes on its own.
- **Run**: type an input, click **Estimate the cost of a run**, tick the confirmation and click **Run**.
  The output appears with links to the output file and the OpenTelemetry traces.
- **Evaluate**: click **Estimate the cost of an evaluation**, confirm, then **Evaluate**. You get the pass
  rate and links to the two result files ([EVALUATION.md](EVALUATION.md)).

If the entry agent has several inputs, give the run input as a JSON object, for example
`{"topic": "tide pools", "language": "English"}`.

## Skipping the planner: upload a spec

Upload a spec file (YAML or JSON, see [SPEC_FORMAT.md](SPEC_FORMAT.md)) and click **Generate from the
uploaded spec**. The spec is checked by the same validator as a plan and the framework is read from the
file. Uploaded specs have no plan, so the UI cannot publish, run or evaluate them: use the commands shown
after generation instead.

## Troubleshooting

| Message or symptom | Cause and fix |
|---|---|
| "The application cannot start" followed by variable names | `.env` is incomplete or wrong. Fix every variable listed and start again. |
| "Missing provider credentials: openai: set OPENAI_API_KEY" | A provider in use has no credentials. Set the variables named in [CONFIGURATION.md](CONFIGURATION.md). |
| "No eligible models for provider 'x'" | Your `.models` file for x has no enabled model that the provider offers. Add or fix entries (quote ids). The discovery option that uses a `.models` file alone exists only in the HTTP API (`models_only` in `POST /models/discover`), not in the UI or plan creation. |
| "Could not list models for provider 'x'" | The provider's list call failed (network or credentials). The app does not silently fall back to the `.models` file. |
| "The planner could not produce a valid plan" | The planner's answer failed validation after the allowed retries. Try again, add detail to the prompt, or raise `PLAN_MAX_RETRIES`. |
| Generate is disabled | The edited plan has errors. Read the list under the form and fix them. |
| "`<folder>` already exists" | A project with that name was generated before. Remove or rename the folder, or change the project name. |
| "Choose a framework first" | Pick a framework before clicking Generate. |
| A generation check shows FAILED | Read its detail. A missing credential or a slow or offline `uv` environment setup is the usual cause. |
| "The template ... has no template.yaml" | The template was never verified. Run `uv run verify-template --framework <maf or strands> --write-manifest`. |
| "Refusing to publish: these files would be committed" | A forbidden file (for example `.env`) is not ignored. Fix the project's `.gitignore`. |
| "The repository ... was created but is empty" | The push failed after the repository was created. Fix the cause and push again, or delete the repository. |
| "The token belongs to 'a', but GITHUB_OWNER is 'b'" | Set `GITHUB_OWNER` to the token's account, or set `GITHUB_OWNER_IS_ORG=true` for an organization. |
