# Evaluation

## Contents
1. [Cases and evaluators](#cases-and-evaluators)
2. [The judge model](#the-judge-model)
3. [Running an evaluation](#running-an-evaluation)
4. [The two result files](#the-two-result-files)
5. [Reading the pass rate](#reading-the-pass-rate)
6. [Cost warning](#cost-warning)

## Cases and evaluators

An evaluation case is part of the spec (see [SPEC_FORMAT.md](SPEC_FORMAT.md)): a `name`, an `input` for the entry agent,
an optional `expected_output`, an optional `rubric`, optional `expected_tools`, and `kinds`:

- `output_rubric`: a judge model scores the output against the case's `rubric` (required for this kind).
- `tool_trajectory`: the tools the agents actually called must include every tool in `expected_tools`
  (required for this kind). Tools called by workers count.

The planner writes at least `EVAL_MIN_CASES` cases covering normal and edge inputs, and you can add more with
`EVAL_CASES_PATH` or by editing the plan. Each case runs `EVAL_REPETITIONS` times. The evaluation uses the chosen
framework's own tooling ([FRAMEWORKS.md](FRAMEWORKS.md)); only local evaluators are used, never hosted ones.

## The judge model

Judge models are always explicit: the framework's default judge (which might belong to a provider you did not
configure) is never used. By default the judge is the highest-rank eligible model among the plan's providers. To
choose another, set both `EVAL_JUDGE_PROVIDER` and `EVAL_JUDGE_MODEL_ID` in `.env` (both or neither). Plans
without rubric cases need no judge.

## Running an evaluation

From the UI: **Estimate the cost of an evaluation**, confirm, **Evaluate**. Over HTTP: `POST /plans/{plan_id}/evaluate`.
By hand, inside the generated project:

```
uv run python eval.py --spec <spec file>
```

The script prints one `key=value` line each for `run_id`, `evaluation` (the results path) and `otel` (the traces path), then a
line such as `pass_rate=0.750 threshold=0.700 passed=True`, and exits non-zero when the pass rate is below `EVAL_PASS_THRESHOLD`. Failing the threshold is a result, not a build failure.

## The two result files

Both are written to `<project>/<RUNS_DIRNAME>/<run id>/` as **separate** files, named by `EVAL_RESULTS_FILENAME` and
`OTEL_TRACES_FILENAME`. Each is validated by its model before it is written.

Evaluation results (`EvalReport`):

```json
{
  "framework": "maf",
  "framework_version": "1.24.0",
  "judge_model": "openai:fake-medium-1",
  "started_at": "2026-11-03T02:00:00+00:00",
  "cases": [
    {
      "name": "fx_basic_question",
      "repetition": 1,
      "scores": {"output_rubric": 0.9},
      "passed": true,
      "reasons": ["score=0.900: Greets the person."],
      "tools_used": [],
      "output_excerpt": "A fixture is a fixed test setup."
    }
  ],
  "summary": {"pass_rate": 1.0, "threshold": 0.7, "passed": true}
}
```

`scores` has one entry per check: `output_rubric`, and for tools `tool_called` (Microsoft Agent Framework) or
`tool_called:<tool name>` (Strands). A case passes only if every score is at least `EVAL_PASS_THRESHOLD`. `reasons` come
from the checks. `output_excerpt` holds the full output. `judge_model` is empty when no case needed a judge.

OpenTelemetry traces (`OtelDump`):

```json
{
  "framework": "maf",
  "run_id": "3f2b9c1d4e5a4b6f8a7c0d1e2f3a4b5c",
  "spans": [
    {"name": "invoke_agent fx_single_helper", "attributes": {"eval.case": "fx_basic_question"}, "events": []}
  ]
}
```

Each span is the JSON form OpenTelemetry produces (name, ids, parent, start and end time, status, attributes, events)
plus the case name in the `eval.case` attribute. With `OTEL_CAPTURE_CONTENT=false` prompt and completion text is
removed; configured secrets are always removed.

## Reading the pass rate

`pass_rate` is the share of (case, repetition) runs that passed. A run that fails to execute (for example a model error)
counts as failed and its reason says why. Use `reasons` and the traces to see what happened; compare `tools_used` with
`expected_tools`; remember that a judge is itself a model, so close calls vary between repetitions.

## Cost warning

An evaluation makes real model calls: every case runs all agents `EVAL_REPETITIONS` times, plus one judge call per
rubric case. It never starts by itself: the UI shows an estimate and needs your confirmation first. The estimate uses
the planner's own token estimates and the prices in your `.models` files, so unknown prices make it partial
([MODEL_SELECTION.md](MODEL_SELECTION.md)).
