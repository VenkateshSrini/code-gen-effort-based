# Developer guide

## Contents
1. [Setup](#setup)
2. [Quality gates](#quality-gates)
3. [Testing approach](#testing-approach)
4. [How KISS, DRY and no-hard-coding are checked](#how-kiss-dry-and-no-hard-coding-are-checked)
5. [Adding a tool](#adding-a-tool)
6. [Adding a provider or a framework](#adding-a-provider-or-a-framework)
7. [Working rules that avoid known mistakes](#working-rules-that-avoid-known-mistakes)

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required (`.python-version` pins 3.12). Use uv for everything:
never `pip`, `requirements.txt`, `poetry` or `virtualenv`.

```
uv sync --locked
cp .env.example .env
```

Fill `.env` ([CONFIGURATION.md](CONFIGURATION.md)). The tests need no `.env` and no network. The commands `uv run
verify-template` and `uv run adaptive-planner` do read it.

## Quality gates

Run from the repository root; all must pass with no errors:

```
uv sync --locked
uv run python -m compileall -q src tests
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests
uv run pytest -q
uv run python -c "import adaptive_planner"
```

Template gates, run for each framework (they need `.env` and take minutes: they create each template's own
environment and run its tests):

```
uv run verify-template --framework maf
uv run verify-template --framework strands
```

Generation gate: generates a project from each of the four example specs for both frameworks and runs it with fake
models (about 12 minutes):

```
uv run python -m pytest gates -q
```

Size check: files over 300 lines or functions over 40 lines fail the KISS rule.

```
uv run python -I -c "import pathlib,sys; sys.path.insert(0,'src'); from adaptive_planner.codechecks import size_violations as s; v=s(sorted(pathlib.Path('src').rglob('*.py')),300,40); print('\n'.join(v) or 'size check clean')"
```

## Testing approach

- Unit tests in `tests/` use fakes and never touch the network or real keys: a scripted fake chat client for the
  planner, fake provider adapters for discovery, a scripted command runner for `uv`, a mocked HTTP transport for GitHub
  and a real `git` pushing to a local bare repository for the publisher.
- Shared factories are in `tests/factories.py`, `tests/fakes.py`, `tests/fake_services.py` and
  `tests/template_factory.py`. Use them; do not copy test data.
- `tests/test_imports.py` fails on import cycles (mypy cannot see them).
- Fixture specs and expectations in `contract_tests/specs/` define the behavior of the spec loader for the app AND for
  every template. `contract_tests/contract_suite.py` runs black-box checks against a template with fake models; each
  template's own tests live in `templates/<framework>/tests/`.
- A test that passes on its first run is suspect: assert specific messages, and try breaking the code on purpose.

## How KISS, DRY and no-hard-coding are checked

- **KISS**: the size check above for the app; `verify-template` applies `TEMPLATE_MAX_FILE_LINES` and
  `TEMPLATE_MAX_FUNCTION_LINES` to templates.
- **DRY**: `verify-template` runs pylint's duplicate-code check over each template (`TEMPLATE_DUPLICATE_MIN_LINES`). The
  app has one service layer used by routes, UI and planner tools, one validator and one reader of environment variables.
- **No hard-coding**: nothing environment-specific is a literal in `src/`. Template code is scanned for the policy's
  `forbidden_literal_patterns` (URLs, model-id-like strings) and for any text copied from the fixture specs;
  `secret_patterns` guard committed files. Model ids in tests are always fake (`fake-small-1`).

## Adding a tool

1. Write the function in an importable module and add it to `config/tools.registry` with a unique snake_case `name`, a
   `description`, a JSON Schema `input_schema` whose properties match the function's parameter names, and
   `implementation: "package.module:function"`.
2. The planner can now use it by name. Or approve a tool the planner proposes: the app generates a typed stub in the
   project's `tools/<name>.py` that returns "not implemented" until you write it and delete the `NOT_IMPLEMENTED = True` line.

Stubs support the types string, integer, number, boolean, arrays of those, and objects; anything else is a generation-time
error.

## Adding a provider or a framework

See the last two sections of [ARCHITECTURE.md](ARCHITECTURE.md).

## Working rules that avoid known mistakes

- Verify every library API, flag, package name and price in the installed package or the official docs before using it;
  record what you verified in [DECISIONS.md](DECISIONS.md).
- Write files with an editor or the file tools. Shell heredocs and scripted replacements that contain backslash escapes
  such as `\n` can silently corrupt a string, and `ruff format` can make a scripted replacement stop matching: check that an
  edit applied, then run the gates.
- YAML: quote model ids and text values that YAML would read as another type (`off`, `no`, `"?"`).
- Keep file operations safe: build new content before overwriting a file.
