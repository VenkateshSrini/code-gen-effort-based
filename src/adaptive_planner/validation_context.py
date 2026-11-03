"""Shared types for the plan validator."""

from dataclasses import dataclass

from adaptive_planner.files import Policy
from adaptive_planner.schemas import (
    ModelInfo,
    Plan,
    ProjectSpec,
    Provider,
    Severity,
    ValidationIssue,
)


@dataclass(frozen=True)
class ValidationContext:
    eligible: list[ModelInfo]
    policy: Policy
    registry_tool_names: frozenset[str]
    eval_min_cases: int
    # From the framework template manifest; None until a framework is chosen.
    supported_providers: frozenset[Provider] | None = None


Subject = Plan | ProjectSpec


def issue(
    code: str,
    message: str,
    agent: str | None = None,
    severity: Severity = Severity.error,
) -> ValidationIssue:
    return ValidationIssue(code=code, agent=agent, message=message, severity=severity)
