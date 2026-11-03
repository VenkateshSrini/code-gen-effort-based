from pathlib import Path
from typing import Any

import pytest
import yaml

from adaptive_planner.contract import SPEC_VERSION
from adaptive_planner.errors import ConfigError
from adaptive_planner.results import SPEC_SCHEMA_FILENAME
from adaptive_planner.schemas import (
    Framework,
    Plan,
    ProjectSpec,
    Provider,
    ToolProposal,
    ToolSpec,
)
from adaptive_planner.spec import (
    build_spec,
    dump_spec,
    load_spec,
    parse_spec,
    schema_text,
    spec_text,
    write_schema_files,
)
from adaptive_planner.validation import has_errors, validate
from tests.conftest import ROOT
from tests.factories import agent_spec, context, make_plan, model_info

SPECS = ROOT / "contract_tests" / "specs"
EXPECTATIONS: dict[str, dict[str, str | bool]] = yaml.safe_load(
    (SPECS / "expectations.yaml").read_text(encoding="utf-8")
)
VALID = [name for name, e in EXPECTATIONS.items() if e.get("valid")]
INVALID = [name for name, e in EXPECTATIONS.items() if not e.get("valid")]
ELIGIBLE = [
    model_info("fake-small-1", "small", 1),
    model_info("fake-medium-1", "medium", 2),
    model_info("fake-anth-1", "small", 1, provider=Provider.anthropic),
]


def issue_codes(spec: ProjectSpec) -> set[str]:
    issues = validate(spec, context(ELIGIBLE))
    return {i.code for i in issues if i.severity.value == "error"}


@pytest.mark.parametrize("name", VALID)
def test_valid_fixtures_load_and_validate(name: str) -> None:
    spec = load_spec(SPECS / name)
    assert spec.spec_version == SPEC_VERSION
    assert not has_errors(validate(spec, context(ELIGIBLE)))


@pytest.mark.parametrize("name", INVALID)
def test_invalid_fixtures_behave_as_expected(name: str) -> None:
    expected = EXPECTATIONS[name]
    if "issue_code" in expected:
        assert expected["issue_code"] in issue_codes(load_spec(SPECS / name))
        return
    with pytest.raises(ConfigError) as info:
        load_spec(SPECS / name)
    needle = str(expected.get("load_error_path") or expected["load_error_contains"])
    assert needle in str(info.value)


@pytest.mark.parametrize("name", VALID)
@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_dump_then_load_round_trips(name: str, fmt: str, tmp_path: Path) -> None:
    spec = load_spec(SPECS / name)
    path = tmp_path / f"spec.{fmt}"
    dump_spec(spec, path, fmt)  # type: ignore[arg-type]  # parametrized literal
    assert load_spec(path) == spec


def test_yaml_uses_block_scalars_and_quotes_yaml_booleans() -> None:
    spec = load_spec(SPECS / "single_agent.yaml")
    text = spec_text(spec, "yaml")
    assert "system_prompt: |" in text
    tricky = spec.model_copy(update={"project_name": "no"})
    assert load_spec_text(spec_text(tricky, "yaml")).project_name == "no"


def load_spec_text(text: str) -> ProjectSpec:
    return parse_spec(text, "inline", as_json=False)


def test_parse_errors_are_clear() -> None:
    with pytest.raises(ConfigError, match="not valid YAML"):
        parse_spec("a: [unclosed", "inline", False)
    with pytest.raises(ConfigError, match="not valid JSON"):
        parse_spec("{nope", "inline", True)
    with pytest.raises(ConfigError, match="mapping"):
        parse_spec("- a\n- b\n", "inline", False)
    raw: dict[str, Any] = yaml.safe_load((SPECS / "single_agent.yaml").read_text())
    del raw["spec_version"]
    with pytest.raises(ConfigError, match="spec_version"):
        parse_spec(yaml.safe_dump(raw), "inline", False)


def test_unreadable_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read spec"):
        load_spec(tmp_path / "missing.yaml")


def test_committed_schema_matches_models(tmp_path: Path) -> None:
    committed = (ROOT / "contract_tests" / SPEC_SCHEMA_FILENAME).read_text(
        encoding="utf-8"
    )
    assert committed == schema_text()
    written = write_schema_files(tmp_path)
    assert {p.name for p in written} == {
        SPEC_SCHEMA_FILENAME,
        "eval_report.schema.json",
        "otel_dump.schema.json",
    }


# ---- build_spec ----

REGISTRY = [
    ToolSpec(
        name="lookup", description="d", input_schema={}, implementation="os.path:join"
    )
]
PROPOSAL = ToolProposal(
    name="fresh", description="new tool", input_schema={}, reason="r"
)


def plan_with_tools(*tools: str, approved_framework: bool = True) -> Plan:
    framework = Framework.maf if approved_framework else None
    return make_plan(
        [agent_spec("a", tools=list(tools))],
        proposed_tools=[PROPOSAL],
        framework=framework,
    )


def test_build_spec_collects_registry_and_approved_tools() -> None:
    spec = build_spec(plan_with_tools("lookup", "fresh"), REGISTRY, {"fresh"})
    assert [t.name for t in spec.tools] == ["lookup", "fresh"]
    assert spec.tools[1].implementation is None  # a stub will be generated
    assert spec.spec_version == SPEC_VERSION and spec.framework is Framework.maf


def test_build_spec_errors() -> None:
    with pytest.raises(ConfigError, match="framework"):
        build_spec(plan_with_tools(approved_framework=False), REGISTRY, set())
    with pytest.raises(ConfigError, match="not approved"):
        build_spec(plan_with_tools("fresh"), REGISTRY, set())
    with pytest.raises(ConfigError, match="not proposals"):
        build_spec(plan_with_tools("lookup"), REGISTRY, {"ghost"})
    with pytest.raises(ConfigError, match="not in the registry"):
        build_spec(plan_with_tools("ghost"), REGISTRY, set())


def test_built_spec_validates_like_the_plan() -> None:
    plan = make_plan(framework=Framework.maf)
    spec = build_spec(plan, [], set())
    ctx = context()
    assert has_errors(validate(spec, ctx)) == has_errors(validate(plan, ctx))
