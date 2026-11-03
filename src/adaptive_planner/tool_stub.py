"""Deterministic tool-stub rendering (section 16.4 step 5). No LLM involved."""

import keyword
import textwrap
from typing import Any

from adaptive_planner.contract import STUB_MARKER
from adaptive_planner.errors import ConfigError
from adaptive_planner.schemas import ToolSpec

_SCALARS = {"string": "str", "integer": "int", "number": "float", "boolean": "bool"}
_BACKSLASH = chr(92)


def _python_type(tool: str, name: str, schema: dict[str, Any]) -> str:
    kind = schema.get("type")
    if kind in _SCALARS:
        return _SCALARS[kind]
    if kind == "object":
        return "dict[str, object]"
    if kind == "array":
        item = (schema.get("items") or {}).get("type")
        if item in _SCALARS:
            return f"list[{_SCALARS[item]}]"
    raise ConfigError(
        f"Tool '{tool}': parameter '{name}' has an unsupported JSON Schema ({schema}). "
        "Supported: string, integer, number, boolean, arrays of these, and objects."
    )


def _check_name(tool: str, name: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ConfigError(
            f"Tool '{tool}': parameter name '{name}' is not a valid Python name."
        )


def _parameters(tool: ToolSpec) -> list[str]:
    schema = tool.input_schema
    if schema.get("type", "object") != "object":
        raise ConfigError(f"Tool '{tool.name}': input_schema must describe an object.")
    required = set(schema.get("required", []))
    properties: dict[str, dict[str, Any]] = schema.get("properties", {})
    needed, optional = [], []
    for name, prop in properties.items():
        _check_name(tool.name, name)
        annotation = _python_type(tool.name, name, prop)
        if name in required:
            needed.append(f"{name}: {annotation}")
        else:
            optional.append(f"{name}: {annotation} | None = None")
    return needed + optional  # Python needs required parameters first


def _docstring(description: str) -> str:
    safe = description.replace(_BACKSLASH, _BACKSLASH * 2).replace('"""', "'''")
    return textwrap.indent(safe.strip(), "    ").lstrip()


def render_tool_stub(tool: ToolSpec) -> str:
    """Source of `tools/<name>.py`: a typed function that reports 'not implemented'."""
    signature = ", ".join(_parameters(tool))
    return (
        f"{STUB_MARKER} = True  # remove this line once the tool is implemented\n\n\n"
        f"def {tool.name}({signature}) -> dict[str, object]:\n"
        f'    """{_docstring(tool.description)}"""\n'
        f'    return {{"status": "not_implemented", "tool": "{tool.name}"}}\n'
    )
