"""Loaders for the `.models`, policy and tool registry files."""

import importlib
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import StrictStr, ValidationError, model_validator

from adaptive_planner.errors import ConfigError
from adaptive_planner.schemas import (
    Complexity,
    Effort,
    EvalCase,
    Framework,
    ModelInfo,
    Provider,
    Strict,
    ToolSpec,
)


class Policy(Strict):
    tiers: list[StrictStr]
    complexity_min_tier: dict[Complexity, StrictStr]
    effort_tiers: dict[Effort, list[StrictStr]]
    forbidden_literal_patterns: list[StrictStr]
    secret_patterns: list[StrictStr]
    forbidden_tool_patterns: list[StrictStr]
    common_dependencies: list[StrictStr]
    framework_dependencies: dict[Framework, list[StrictStr]]
    required_gitignore_entries: list[StrictStr]

    @model_validator(mode="after")
    def _check(self) -> "Policy":
        problems: list[str] = []
        known = set(self.tiers)
        problems += [
            f"complexity_min_tier is missing '{c}'"
            for c in Complexity
            if c not in self.complexity_min_tier
        ]
        for complexity, tier in self.complexity_min_tier.items():
            if tier not in known:
                problems.append(
                    f"complexity_min_tier.{complexity}: unknown tier '{tier}'"
                )
        if set(self.effort_tiers) != {Effort.low, Effort.high}:
            problems.append("effort_tiers must define exactly 'low' and 'high'")
        for key, tiers in self.effort_tiers.items():
            if not tiers:
                problems.append(f"effort_tiers.{key} must not be empty")
            problems += [
                f"effort_tiers.{key}: unknown tier '{t}'"
                for t in tiers
                if t not in known
            ]
        for pattern in [
            *self.forbidden_literal_patterns,
            *self.secret_patterns,
            *self.forbidden_tool_patterns,
        ]:
            try:
                re.compile(pattern)
            except re.error as error:
                problems.append(
                    f"forbidden_literal_patterns: '{pattern}' does not compile ({error})"
                )
        if problems:
            raise ValueError("; ".join(problems))
        return self


class ModelsFile(Strict):
    provider: Provider
    models: list[dict[str, Any]]  # entries are validated one by one into ModelInfo


class ToolRegistry(Strict):
    tools: list[ToolSpec]


def _read_yaml(path: Path) -> Any:  # YAML is untyped until validated
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"{path}: cannot read file ({error}).") from None


def format_errors(error: ValidationError, path: Path | str) -> str:
    lines = [
        f"{path}: {'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
        for e in error.errors(include_input=False, include_url=False)
    ]
    return "\n".join(lines)


def load_policy(path: Path) -> Policy:
    try:
        return Policy.model_validate(_read_yaml(path))
    except ValidationError as error:
        raise ConfigError(format_errors(error, path)) from None


def load_models_file(path: Path, policy: Policy) -> list[ModelInfo]:
    """Load one `<provider>.models` file. Checks tiers and duplicate ids."""
    try:
        header = ModelsFile.model_validate(_read_yaml(path))
        models = [
            ModelInfo.model_validate({**m, "provider": header.provider})
            for m in header.models
        ]
    except ValidationError as error:
        raise ConfigError(format_errors(error, path)) from None
    seen: set[str] = set()
    for model in models:
        if model.tier not in policy.tiers:
            raise ConfigError(
                f"{path}: model '{model.id}' has unknown tier '{model.tier}'."
            )
        if model.id in seen:
            raise ConfigError(f"{path}: duplicate model id '{model.id}'.")
        seen.add(model.id)
    return models


def check_importable(implementation: str) -> None:
    """Raise ValueError unless 'package.module:function' can be imported."""
    module_name, _, attribute = implementation.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise ValueError(f"cannot import module '{module_name}' ({error})") from None
    if not attribute or not callable(getattr(module, attribute, None)):
        raise ValueError(f"'{module_name}' has no callable '{attribute}'")


def load_tool_registry(path: Path) -> list[ToolSpec]:
    try:
        registry = ToolRegistry.model_validate(_read_yaml(path))
    except ValidationError as error:
        raise ConfigError(format_errors(error, path)) from None
    names: set[str] = set()
    for tool in registry.tools:
        if tool.name in names:
            raise ConfigError(f"{path}: duplicate tool '{tool.name}'.")
        names.add(tool.name)
        try:
            if tool.implementation is None:
                raise ValueError("registry tools need an 'implementation'")
            check_importable(tool.implementation)
        except ValueError as error:
            raise ConfigError(f"{path}: tool '{tool.name}': {error}.") from None
    return registry.tools


def load_eval_cases(path: Path) -> list[EvalCase]:
    """Extra user-supplied eval cases (EVAL_CASES_PATH): a YAML list shaped like the
    spec's `eval_cases`."""
    data = _read_yaml(path)
    if not isinstance(data, list):
        raise ConfigError(f"{path}: expected a YAML list of eval cases.")
    try:
        cases = [EvalCase.model_validate(item) for item in data]
    except ValidationError as error:
        raise ConfigError(format_errors(error, path)) from None
    names = [c.name for c in cases]
    if len(set(names)) != len(names):
        raise ConfigError(f"{path}: eval case names must be unique.")
    return cases
