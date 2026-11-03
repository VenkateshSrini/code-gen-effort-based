"""Resolve the spec's tools to callables: an import path, or a generated stub in tools/."""

import importlib
import sys
from collections.abc import Callable, Mapping

from agent_project.errors import ConfigError
from agent_project.spec_model import ProjectSpec

STUB_MARKER = "NOT_IMPLEMENTED"  # module constant in generated stubs
STUB_PACKAGE = "tools"

Tool = Callable[..., object]


def _import(path: str) -> Tool:
    module_name, _, attribute = path.partition(":")
    module = importlib.import_module(module_name)
    function = getattr(module, attribute or module_name.rsplit(".", 1)[-1], None)
    if not callable(function):
        raise ImportError(f"'{module_name}' has no callable '{attribute}'")
    return function  # type: ignore[no-any-return]  # callable() narrows to Any here


def resolve_tools(spec: ProjectSpec) -> dict[str, Tool]:
    """Name -> callable for every tool of the spec. One clear error naming a bad tool."""
    resolved: dict[str, Tool] = {}
    for tool in spec.tools:
        path = tool.implementation or f"{STUB_PACKAGE}.{tool.name}:{tool.name}"
        try:
            resolved[tool.name] = _import(path)
        except ImportError as error:
            raise ConfigError(
                f"Tool '{tool.name}' cannot be loaded from '{path}': {error}."
            ) from None
    return resolved


def stub_tool_names(tools: Mapping[str, Tool]) -> list[str]:
    """Tools whose module still carries the NOT_IMPLEMENTED marker (generated stubs)."""
    names = []
    for name, function in tools.items():
        module = sys.modules.get(getattr(function, "__module__", ""))
        if module is not None and getattr(module, STUB_MARKER, False):
            names.append(name)
    return names
