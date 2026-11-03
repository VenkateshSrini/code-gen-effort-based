"""`verify-template` checks that only read files (no subprocess). Each returns failures."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from adaptive_planner.codechecks import size_violations, string_literals
from adaptive_planner.contract import (
    DEV_DEPENDENCIES,
    IGNORED_DIRS,
    SPECS_DIRNAME,
    is_allowed_path,
    required_files,
)
from adaptive_planner.files import Policy
from adaptive_planner.schemas import Framework

TEXT_SUFFIXES = frozenset(
    {".py", ".md", ".toml", ".yaml", ".yml", ".txt", ".example", ""}
)


@dataclass(frozen=True)
class CheckEnv:
    """Everything the checks need, gathered once."""

    template_dir: Path
    package: str
    framework: Framework
    policy: Policy
    max_file_lines: int
    max_function_lines: int
    duplicate_min_lines: int
    timeout: float
    contract_root: (
        Path  # CONTRACT_TESTS_DIR: holds specs/, spec.schema.json and <framework>/
    )

    @property
    def specs_dir(self) -> Path:
        return self.contract_root / SPECS_DIRNAME

    @property
    def framework_tests_dir(self) -> Path:
        return self.contract_root / self.framework.value


def find_package(template_dir: Path) -> str | None:
    """The single package directory under src/, or None."""
    src = template_dir / "src"
    packages = [
        p.name for p in src.iterdir() if p.is_dir() and (p / "__init__.py").exists()
    ]
    return packages[0] if len(packages) == 1 else None


def template_files(env: CheckEnv) -> list[Path]:
    return sorted(
        p
        for p in env.template_dir.rglob("*")
        if p.is_file() and not IGNORED_DIRS & set(p.relative_to(env.template_dir).parts)
    )


def relative(env: CheckEnv, path: Path) -> str:
    return path.relative_to(env.template_dir).as_posix()


def code_files(env: CheckEnv) -> list[Path]:
    """Application code: everything except tests."""
    return [
        p
        for p in template_files(env)
        if p.suffix == ".py" and not relative(env, p).startswith("tests/")
    ]


def _text_files(env: CheckEnv) -> list[Path]:
    return [
        p
        for p in template_files(env)
        if p.suffix in TEXT_SUFFIXES and p.name != "uv.lock"
    ]


def check_files(env: CheckEnv) -> list[str]:
    present = {relative(env, p) for p in template_files(env)}
    extra = [
        f"[files] not allowed by the contract: {r}"
        for r in sorted(present)
        if not is_allowed_path(r, env.package)
    ]
    missing = [
        f"[files] required file is missing: {r}"
        for r in required_files(env.package)
        if r not in present
    ]
    return extra + missing


def _requirement_name(requirement: str) -> str | None:
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", requirement.strip())
    return re.sub(r"[-_.]+", "-", match.group()).lower() if match else None


def _requirements(values: Any) -> list[str]:  # parsed TOML is untyped
    return [v for v in values if isinstance(v, str)]


def declared_dependencies(pyproject: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(runtime requirements, dev requirements) from pyproject.toml."""
    project = pyproject.get("project", {})
    runtime = _requirements(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        runtime += _requirements(extra)
    dev = _requirements(
        pyproject.get("tool", {}).get("uv", {}).get("dev-dependencies", [])
    )
    for group in pyproject.get("dependency-groups", {}).values():
        dev += _requirements(group)
    return runtime, dev


def check_dependencies(env: CheckEnv) -> list[str]:
    try:
        pyproject = tomllib.loads(
            (env.template_dir / "pyproject.toml").read_text(encoding="utf-8")
        )
    except (OSError, tomllib.TOMLDecodeError) as error:
        return [f"[dependencies] pyproject.toml cannot be read: {error}"]
    allowed = {
        n
        for n in map(
            _requirement_name,
            [
                *env.policy.common_dependencies,
                *env.policy.framework_dependencies[env.framework],
            ],
        )
        if n
    }
    runtime, dev = declared_dependencies(pyproject)
    problems = []
    for requirement in runtime:
        if _requirement_name(requirement) not in allowed:
            problems.append(
                f"[dependencies] '{requirement}' is not in the policy allow-lists"
            )
    for requirement in dev:
        name = _requirement_name(requirement)
        if name not in allowed and name not in DEV_DEPENDENCIES:
            problems.append(
                f"[dependencies] dev dependency '{requirement}' is not allowed"
            )
    return problems


def check_package_managers(env: CheckEnv) -> list[str]:
    patterns = [re.compile(p) for p in env.policy.forbidden_tool_patterns]
    problems = []
    for path in _text_files(env):
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
        ):
            if any(pattern.search(line) for pattern in patterns):
                problems.append(
                    f"[package-manager] {relative(env, path)}:{number} mentions another package manager (use uv only)"
                )
    return problems


def check_sizes(env: CheckEnv) -> list[str]:
    found = size_violations(code_files(env), env.max_file_lines, env.max_function_lines)
    return [f"[kiss] {line}" for line in found]


def check_literals(env: CheckEnv) -> list[str]:
    """No literal in application code may match a forbidden pattern (URLs, model ids)."""
    patterns = [re.compile(p) for p in env.policy.forbidden_literal_patterns]
    problems = []
    for path in code_files(env):
        for line, value in string_literals(path):
            for pattern in patterns:
                if pattern.search(value):
                    problems.append(
                        f"[hard-coding] {relative(env, path)}:{line} literal matches '{pattern.pattern}'"
                    )
    return problems


def check_gitignore(env: CheckEnv) -> list[str]:
    path = env.template_dir / ".gitignore"
    entries = (
        {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()}
        if path.exists()
        else set()
    )
    return [
        f"[hygiene] .gitignore is missing '{e}'"
        for e in env.policy.required_gitignore_entries
        if e not in entries
    ]


def env_example_entries(env: CheckEnv) -> dict[str, str]:
    path = env.template_dir / ".env.example"
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            entries[key.strip()] = value.strip()
    return entries


def check_secrets(env: CheckEnv) -> list[str]:
    """.env.example values must be empty; no key-like string may be committed."""
    problems = []
    if (env.template_dir / ".env.example").exists():
        filled = [k for k, v in env_example_entries(env).items() if v]
        problems += [
            f"[hygiene] .env.example sets a value for {k} (must be empty)"
            for k in filled
        ]
    patterns = [re.compile(p) for p in env.policy.secret_patterns]
    for path in _text_files(env):
        text = path.read_text(encoding="utf-8", errors="ignore")
        problems += [
            f"[hygiene] {relative(env, path)} contains a key-like string"
            for p in patterns
            if p.search(text)
        ]
    return problems
