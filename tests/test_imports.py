"""Guard against circular imports (mypy cannot see them; they only fail at runtime).

Builds the import graph of the package from the AST (module-level imports only, with the
implicit import of every parent package `__init__`) and fails on any cycle.
"""

import ast
from pathlib import Path

from tests.conftest import ROOT

PACKAGE = "adaptive_planner"
SRC = ROOT / "src"


def module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def import_graph() -> dict[str, set[str]]:
    files = {module_name(p): p for p in (SRC / PACKAGE).rglob("*.py")}
    graph: dict[str, set[str]] = {name: set() for name in files}
    for name, path in files.items():
        for node in ast.parse(
            path.read_text(encoding="utf-8")
        ).body:  # module level only
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                targets = [node.module] + [
                    f"{node.module}.{a.name}" for a in node.names
                ]
            for target in targets:
                parts = target.split(".")
                prefixes = [".".join(parts[: i + 1]) for i in range(len(parts))]
                # importing x.y.z also initialises package x.y, unless this module is inside it
                # (then Python is already importing that package)
                graph[name] |= {
                    p
                    for p in prefixes
                    if p in files and p != name and not name.startswith(p + ".")
                }
    return graph


def find_cycle(graph: dict[str, set[str]]) -> list[str] | None:
    state: dict[str, int] = {}  # 1 = on the current path, 2 = done

    def visit(node: str, path: list[str]) -> list[str] | None:
        state[node] = 1
        for nxt in sorted(graph[node]):
            if state.get(nxt) == 1:
                return [*path[path.index(nxt) :], nxt] if nxt in path else [node, nxt]
            if nxt not in state and (cycle := visit(nxt, [*path, nxt])):
                return cycle
        state[node] = 2
        return None

    for start in sorted(graph):
        if start not in state and (cycle := visit(start, [start])):
            return cycle
    return None


def test_package_has_no_import_cycles() -> None:
    cycle = find_cycle(import_graph())
    assert cycle is None, " -> ".join(cycle or [])


def test_the_guard_detects_a_cycle() -> None:
    assert find_cycle({"a": {"b"}, "b": {"c"}, "c": {"a"}}) is not None
    assert find_cycle({"a": {"b"}, "b": set()}) is None


def test_the_guard_catches_the_publisher_bug(
    tmp_path: Path, monkeypatch: object
) -> None:
    """An outside module importing a package submodule, while that package imports it back."""
    graph = {"pkg": {"pkg.pub"}, "pkg.pub": {"pkg"}, "pkg.state": set()}
    assert find_cycle(graph) is not None
