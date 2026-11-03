"""The spec file: build it from a plan, load it, dump it, export its schema.

These are the only functions in the main app that read or write spec files.
YAML is canonical; `.json` files are accepted by the same loader.
"""

import json
from collections.abc import Collection
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from adaptive_planner.contract import SPEC_VERSION
from adaptive_planner.errors import ConfigError
from adaptive_planner.files import format_errors
from adaptive_planner.results import SPEC_SCHEMA_FILENAME, export_json_schemas
from adaptive_planner.schemas import Plan, ProjectSpec, ToolSpec

SpecFormat = Literal["yaml", "json"]
JSON_SUFFIX = ".json"  # file extension that selects the JSON parser


def _used_tool_names(plan: Plan) -> list[str]:
    return list(dict.fromkeys(t for a in plan.agents for t in a.tools))


def _spec_tools(
    plan: Plan, registry: list[ToolSpec], approved: Collection[str]
) -> list[ToolSpec]:
    """Registry tools the agents use, plus every approved proposal (as stubs)."""
    proposals = {p.name: p for p in plan.proposed_tools}
    unknown = sorted(set(approved) - set(proposals))
    if unknown:
        raise ConfigError(
            f"Approved tools are not proposals of this plan: {', '.join(unknown)}."
        )
    by_name = {t.name: t for t in registry}
    tools = [by_name[n] for n in _used_tool_names(plan) if n in by_name]
    for name in _used_tool_names(plan):
        if name not in by_name and name not in approved:
            raise ConfigError(
                f"Tool '{name}' is not in the registry and was not approved."
            )
    for name in approved:
        p = proposals[name]
        tools.append(
            ToolSpec(
                name=p.name, description=p.description, input_schema=p.input_schema
            )
        )
    return tools


def build_spec(
    plan: Plan, registry: list[ToolSpec], approved_tools: Collection[str]
) -> ProjectSpec:
    """Pure: a plan with a chosen framework becomes the spec file content."""
    if plan.framework is None:
        raise ConfigError("Choose a framework before building the spec.")
    return ProjectSpec(
        spec_version=SPEC_VERSION,
        project_name=plan.project_name,
        framework=plan.framework,
        providers=plan.providers,
        effort=plan.effort,
        topology=plan.topology,
        topology_justification=plan.topology_justification,
        entry_agent=plan.entry_agent,
        merge_step=plan.merge_step,
        tools=_spec_tools(plan, registry, approved_tools),
        agents=plan.agents,
        eval_cases=plan.eval_cases,
    )


def parse_spec(text: str, source: str, as_json: bool) -> ProjectSpec:
    """Parse spec text (safe YAML, or JSON) into a ProjectSpec. One error naming the field path."""
    try:
        data: Any = json.loads(text) if as_json else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise ConfigError(
            f"{source}: not valid {'JSON' if as_json else 'YAML'} ({error})."
        ) from None
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: the spec must be a mapping of fields.")
    version = data.get("spec_version")
    if (
        isinstance(version, int)
        and not isinstance(version, bool)
        and version != SPEC_VERSION
    ):
        raise ConfigError(
            f"{source}: unsupported spec_version {version}; this app supports {SPEC_VERSION}."
        )
    try:
        return ProjectSpec.model_validate(data)
    except ValidationError as error:
        raise ConfigError(format_errors(error, source)) from None


def load_spec(path: Path) -> ProjectSpec:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"{path}: cannot read spec ({error}).") from None
    return parse_spec(text, str(path), path.suffix.lower() == JSON_SUFFIX)


class _Dumper(yaml.SafeDumper):
    """Safe YAML dumper that writes multi-line strings as readable block scalars."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _represent_str)


def spec_text(spec: ProjectSpec, fmt: SpecFormat) -> str:
    data = spec.model_dump(mode="json")
    if fmt == "json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return yaml.dump(
        data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100
    )


def dump_spec(spec: ProjectSpec, path: Path, fmt: SpecFormat) -> None:
    path.write_text(spec_text(spec, fmt), encoding="utf-8")


def schema_text() -> str:
    """The JSON Schema of the spec file, for editor validation (`spec.schema.json`)."""
    schema = export_json_schemas()[SPEC_SCHEMA_FILENAME]
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def write_schema_files(directory: Path) -> list[Path]:
    """Write every exported JSON Schema into `directory`."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, schema in export_json_schemas().items():
        path = directory / name
        path.write_text(
            json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        written.append(path)
    return written
