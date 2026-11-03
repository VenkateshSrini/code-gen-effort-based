"""Small AST helpers shared by the template checks and the project's own gates."""

import ast
from collections.abc import Iterable
from pathlib import Path


def python_files(root: Path, ignored: Iterable[str] = ()) -> list[Path]:
    skip = set(ignored)
    return sorted(
        p for p in root.rglob("*.py") if not skip & set(p.relative_to(root).parts)
    )


def size_violations(
    files: Iterable[Path], max_file_lines: int, max_function_lines: int
) -> list[str]:
    """Files over the line limit and functions over the line limit."""
    problems = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        count = len(text.splitlines())
        if count > max_file_lines:
            problems.append(f"{path.name}: {count} lines (limit {max_file_lines})")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                if length > max_function_lines:
                    problems.append(
                        f"{path.name}: function '{node.name}' is {length} lines "
                        f"(limit {max_function_lines})"
                    )
    return problems


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def string_literals(path: Path) -> list[tuple[int, str]]:
    """(line, value) of every string literal in a file, docstrings excluded."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = _docstring_nodes(tree)
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docs
    ]


def imported_names(path: Path) -> list[tuple[str, list[str]]]:
    """Absolute imports as (module, names). `import a.b` gives ('a.b', [])."""
    found: list[tuple[str, list[str]]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [(alias.name, []) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.module, [alias.name for alias in node.names]))
    return found
