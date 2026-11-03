# Adaptive Multi-Agent Planner

## Contents
1. [What it is](#what-it-is)
2. [Quick start](#quick-start)
3. [Documents](#documents)

## What it is

You describe a job and pick the model providers and an effort level. A planner (a Microsoft Agent
Framework agent) decides how many agents are needed and chooses a model for each. You review and
edit the plan in a web UI. The app then generates a runnable project: it copies a verified
template for the framework you choose (Microsoft Agent Framework or AWS Strands Agents) and writes
a spec file that holds everything specific to your job. No language model writes code at any
point. The app can also run the project, evaluate it, and publish it to a new GitHub repository.

## Quick start

```
uv sync --locked
cp .env.example .env
```

Edit `.env` (see [CONFIGURATION.md](CONFIGURATION.md)), then start the app:

```
uv run adaptive-planner
```

Open `http://<API_HOST>:<API_PORT><UI_MOUNT_PATH>` (for example `http://127.0.0.1:8000/ui`). The
HTTP API is on the same port; `/docs` shows it interactively.

Before the first plan, fill the `.models` files for the providers you use and set their
credentials. If the configuration is wrong the app prints one message that lists every problem and
exits.

## Documents

| Document | What is in it |
|---|---|
| [USER_GUIDE.md](USER_GUIDE.md) | Step-by-step walkthrough of the UI, with troubleshooting |
| [CONFIGURATION.md](CONFIGURATION.md) | Every `.env` variable, provider credentials, the config file formats |
| [SPEC_FORMAT.md](SPEC_FORMAT.md) | The spec file: fields, validation, editing by hand |
| [API_REFERENCE.md](API_REFERENCE.md) | Every HTTP route with request and response shapes |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, data flow, design decisions, how to extend |
| [MODEL_SELECTION.md](MODEL_SELECTION.md) | Tiers, ranks, effort rules, cost estimates |
| [FRAMEWORKS.md](FRAMEWORKS.md) | The two templates, providers each supports, differences |
| [EVALUATION.md](EVALUATION.md) | Evaluation cases, the judge, the two result files |
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | Setup, quality gates, tests, adding a tool, provider or framework |
| [DECISIONS.md](DECISIONS.md) | Assumptions, decisions, questions asked, what was not verified |
| [BUILD_PLAN.md](BUILD_PLAN.md) | The original build plan and lessons learned |
