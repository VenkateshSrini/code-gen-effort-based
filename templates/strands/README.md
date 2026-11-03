# Agent project (AWS Strands Agents)

The spec file defines everything: the agents, their prompts, models, tools, topology and
evaluation cases. The code never changes between projects.

Supported providers: Anthropic, OpenAI, Amazon Bedrock and Google Vertex AI. A spec that uses
another provider is rejected with a clear message.

## Set up

1. Copy `.env.example` to `.env` and fill in the values you need. Credentials are only
   required for the providers your spec uses.
2. Install: `uv sync --locked`

## Use

```
uv run python run.py --spec <spec file> --validate-only
uv run python run.py --spec <spec file> --input "your text"
uv run python eval.py --spec <spec file>
```

- `--validate-only` loads the spec, checks credentials and tools. It calls no model.
- `run.py` options: `--input`, `--input-file` (a `.json` file maps input names to texts),
  `--otel-out <file>` (writes the OpenTelemetry traces as JSON).
- `eval.py` runs every evaluation case, writes the results and the traces as two separate
  JSON files under `RUNS_DIRNAME/<run id>/`, and exits non-zero when the pass rate is below
  `EVAL_PASS_THRESHOLD`. Evaluation makes real model calls and costs money.
- Agents whose `max_output_tokens` is empty use `DEFAULT_MAX_OUTPUT_TOKENS`. Anthropic models
  require a value, so set one of the two for Anthropic agents.
- Tools marked as stubs in `tools/` return "not implemented" until you write them. Remove the
  `NOT_IMPLEMENTED = True` line from a stub once its function is real.

## Check

```
uv run pytest -q
uv run ruff check .
uv run mypy --strict src tests run.py eval.py tools
```
