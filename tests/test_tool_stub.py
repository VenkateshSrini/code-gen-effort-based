import ast
from pathlib import Path
from typing import Any

import pytest
from mypy import api as mypy_api

from adaptive_planner.contract import STUB_MARKER
from adaptive_planner.errors import ConfigError
from adaptive_planner.schemas import ToolSpec
from adaptive_planner.tool_stub import render_tool_stub


def tool(
    properties: dict[str, Any], required: list[str] | None = None, **kw: Any
) -> ToolSpec:
    schema = {"type": "object", "properties": properties, "required": required or []}
    return ToolSpec(
        name=kw.get("name", "do_it"),
        description=kw.get("description", "Does it."),
        input_schema=schema,
    )


def signature_of(source: str) -> str:
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef))
    return ast.unparse(node.args)


def test_each_supported_type() -> None:
    stub = render_tool_stub(
        tool(
            {
                "s": {"type": "string"},
                "i": {"type": "integer"},
                "n": {"type": "number"},
                "b": {"type": "boolean"},
                "ls": {"type": "array", "items": {"type": "string"}},
                "li": {"type": "array", "items": {"type": "integer"}},
                "o": {"type": "object"},
            },
            required=["s", "i", "n", "b", "ls", "li", "o"],
        )
    )
    assert signature_of(stub) == (
        "s: str, i: int, n: float, b: bool, ls: list[str], li: list[int], o: dict[str, object]"
    )


def test_optional_params_come_last_with_none_default() -> None:
    stub = render_tool_stub(
        tool({"a": {"type": "string"}, "b": {"type": "integer"}}, required=["b"])
    )
    assert signature_of(stub) == "b: int, a: str | None=None"


@pytest.mark.parametrize(
    "bad",
    [
        {"x": {"type": "array", "items": {"type": "object"}}},
        {"x": {"type": "array"}},
        {"x": {"anyOf": [{"type": "string"}]}},
        {"x": {"type": "null"}},
        {"class": {"type": "string"}},
        {"not valid": {"type": "string"}},
    ],
)
def test_unsupported_or_invalid_parameters_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="do_it"):
        render_tool_stub(tool(bad))


def test_non_object_schema_rejected() -> None:
    with pytest.raises(ConfigError, match="object"):
        render_tool_stub(
            ToolSpec(name="t", description="d", input_schema={"type": "string"})
        )


def test_description_cannot_break_the_docstring() -> None:
    nasty = 'Say """hello""" and use a backslash \\ here.\nSecond line.'
    stub = render_tool_stub(tool({}, description=nasty))
    ast.parse(stub)  # still valid Python
    namespace: dict[str, Any] = {}
    exec(stub, namespace)  # noqa: S102  # run the generated stub to check its contract
    result = namespace["do_it"]()
    assert result == {"status": "not_implemented", "tool": "do_it"}
    assert namespace[STUB_MARKER] is True


def test_stub_compiles_and_passes_mypy_strict(tmp_path: Path) -> None:
    stub = render_tool_stub(
        tool(
            {
                "query": {"type": "string"},
                "limit": {"type": "integer"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
            required=["query"],
            name="search_things",
        )
    )
    path = tmp_path / "search_things.py"
    path.write_text(stub, encoding="utf-8")
    stdout, stderr, status = mypy_api.run(["--strict", str(path)])
    assert status == 0, stdout + stderr
