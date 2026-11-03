# The spec file

## Contents
1. [What it is](#what-it-is)
2. [Why YAML, and how JSON is accepted](#why-yaml-and-how-json-is-accepted)
3. [Fields](#fields)
4. [Example](#example)
5. [Validation rules and typical errors](#validation-rules-and-typical-errors)
6. [Editing a spec by hand](#editing-a-spec-by-hand)
7. [Version policy](#version-policy)

## What it is

The spec file holds everything that differs between generated projects: the agents, their prompts,
models, tools, the topology and the evaluation cases. The project's code never changes; swap the spec
and you get different agents. The app writes the file at generation time (`SPEC_FILENAME`,
`SPEC_FORMAT`). No secret ever appears in it.

## Why YAML, and how JSON is accepted

Prompts are long multi-line text. YAML block scalars (`|`) keep them readable and easy to compare in a
diff, comments are allowed, and people edit the file by hand. JSON is accepted too, for specs produced by
tools: the loader picks the parser by extension (`.json` is JSON, anything else is safe YAML) and both feed
the same strict model.

YAML's known traps are neutralized: files are loaded with the safe loader only, values are strictly typed
(a bare `no` in a text field is an error, not a boolean), unknown keys are errors (typos fail loudly),
error messages name the field path, and a JSON Schema is exported for editor validation
(`contract_tests/spec.schema.json`). Two traps remain yours to avoid: quote text values that YAML would read
as something else (`"?"`, `"no"`, `"1.0"`), and quote model ids.

## Fields

| Field | Meaning |
|---|---|
| `spec_version` | Integer, required. Currently `1`. |
| `project_name` | Text. |
| `framework` | `maf` or `strands`. |
| `providers` | Providers the agents use. |
| `effort` | `low`, `medium` or `high`. |
| `topology` | `pipeline`, `orchestrator_worker` or `parallel`. |
| `topology_justification` | One line. |
| `entry_agent` | Orchestrator, first pipeline step, or a parallel agent. |
| `merge_step` | Agent name; required for `parallel`, `null` otherwise. |
| `tools` | Tools the agents use: `name`, `description`, `input_schema` (JSON Schema), `implementation` (`package.module:function`, or `null` for a generated stub in `tools/<name>.py`). |
| `agents` | The agents (below). |
| `eval_cases` | Evaluation cases (below). |

Agent: `name` (unique snake_case), `role`, `system_prompt`, `user_prompt_template` (with `{placeholders}`),
`inputs` (the placeholder names), `tools` (names from `tools`), `complexity`
(`low|medium|high|critical`), `model` (`provider` and `id`), `model_rationale`, `upgrade_justification`
(optional), `estimate` (`calls_per_run`, `input_tokens_per_call`, `output_tokens_per_call`, positive
integers, estimates only), `temperature` and `max_output_tokens` (optional, `null` for none).

Evaluation case: `name`, `input` (placeholder name to text, for the entry agent), `expected_output`
(optional), `rubric` (optional), `expected_tools` (optional list), `kinds` (`output_rubric` and/or
`tool_trajectory`).

How agents receive their input (assumption A8, confirmed):

- The entry agent gets the case input, one value per name in its `inputs`.
- Every other pipeline step, every worker, and the merge agent receives ONE text (the previous output,
  the orchestrator's task, or the joined results of the parallel agents), so it declares exactly one input.
- Independent parallel agents get the same inputs as the entry agent.

## Example

```yaml
spec_version: 1
project_name: Fixture Single
framework: maf
providers: [openai]
effort: medium
topology: orchestrator_worker
topology_justification: One agent is enough for this fixture.
entry_agent: fx_single_helper
merge_step: null
tools: []
agents:
  - name: fx_single_helper
    role: Answers one question per run.
    system_prompt: |
      You answer the fixture question in one short sentence.
    user_prompt_template: |
      Question: {question}
    inputs: [question]
    tools: []
    model: {provider: openai, id: fake-small-1}
    temperature: null
    max_output_tokens: null
    complexity: low
    model_rationale: A small model is enough for a one-line answer.
    estimate: {calls_per_run: 1, input_tokens_per_call: 200, output_tokens_per_call: 50}
eval_cases:
  - name: fx_basic_question
    input: {question: "What is a fixture?"}
    expected_output: null
    rubric: The answer is one short sentence.
    expected_tools: []
    kinds: [output_rubric]
```

The same spec as JSON (`project.json`), written by the app's own dumper:

```json
{
  "spec_version": 1,
  "project_name": "Fixture Single",
  "framework": "maf",
  "providers": [
    "openai"
  ],
  "effort": "medium",
  "topology": "orchestrator_worker",
  "topology_justification": "One agent is enough for this fixture.",
  "entry_agent": "fx_single_helper",
  "merge_step": null,
  "tools": [],
  "agents": [
    {
      "name": "fx_single_helper",
      "role": "Answers one question per run.",
      "system_prompt": "You answer the fixture question in one short sentence.\n",
      "user_prompt_template": "Question: {question}\n",
      "inputs": [
        "question"
      ],
      "tools": [],
      "complexity": "low",
      "model": {
        "provider": "openai",
        "id": "fake-small-1"
      },
      "model_rationale": "A small model is enough for a one-line answer.",
      "upgrade_justification": null,
      "estimate": {
        "calls_per_run": 1,
        "input_tokens_per_call": 200,
        "output_tokens_per_call": 50
      },
      "temperature": null,
      "max_output_tokens": null
    }
  ],
  "eval_cases": [
    {
      "name": "fx_basic_question",
      "input": {
        "question": "What is a fixture?"
      },
      "expected_output": null,
      "rubric": "The answer is one short sentence.",
      "expected_tools": [],
      "kinds": [
        "output_rubric"
      ]
    },
    {
      "name": "fx_odd_question",
      "input": {
        "question": "?"
      },
      "expected_output": null,
      "rubric": "The answer admits the question is unclear.",
      "expected_tools": [],
      "kinds": [
        "output_rubric"
      ]
    }
  ]
}
```

More complete examples (single agent, orchestrator with workers, pipeline, parallel with merge) are in
`contract_tests/specs/`; the invalid ones in `contract_tests/specs/invalid/` show each kind of mistake.

## Validation rules and typical errors

The app checks a spec with the plan validator (models eligible, effort rule, tools, placeholders, topology,
input rules, evaluation cases, provider support by the framework). A project's own loader checks the shape
and what is needed to run safely. Typical messages:

| Message | Meaning |
|---|---|
| `spec.yaml: agents.0.bogus: Extra inputs are not permitted` | A key that does not exist (usually a typo). |
| `spec.yaml: project_name: Input should be a valid string` | A text field got another type, for example a bare `no`. |
| `spec.yaml: topology: Field required` | A required field is missing. |
| `spec.yaml: unsupported spec_version 2; this app supports 1.` | The version is not supported. |
| `agents: duplicate agent name 'x'` | Two agents share a name. |
| `entry_agent: 'x' is not an agent` | The entry agent does not exist. |
| `agents.x.inputs: undeclared placeholders ['y']` | The prompt template uses `{y}` but `inputs` does not list it. |
| `merge_step: the parallel topology needs an existing agent here` | A parallel spec without a valid merge step. |
| `agents.x.inputs: must declare exactly one input` | A pipeline step, worker or merge agent with other than one input. |

## Editing a spec by hand

1. Open the generated spec (in the project folder, or download it from the UI).
2. Change prompts, estimates, tools or cases. Keep the structure, and quote risky values.
3. Check it without calling any model, from the project folder:

```
uv run python run.py --spec <spec file> --validate-only
```

4. Run it with `--spec <spec file> --input "your text"`, or evaluate it with `eval.py --spec <spec file>`
   (see the project's README). Or upload it in the UI to generate a fresh project from it.

## Version policy

`spec_version` is currently `1`. A template and the app both reject any other version with a clear message.
Any change that makes an old spec invalid or changes its meaning needs a new version number, and every
template must then be updated and verified again (`uv run verify-template`) before the app will use it.
