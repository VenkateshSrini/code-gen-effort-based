"""verify-template: example-spec content must never appear in template code."""

from pathlib import Path
from typing import Any

import yaml

from adaptive_planner.contract import EXPECTATIONS_FILENAME, MIN_SPEC_CONTENT_CHARS
from adaptive_planner.template_static import CheckEnv, code_files


def _spec_values(raw: dict[str, Any]) -> list[str]:
    """Content strings of a spec: names, prompts, ids, rubrics, case inputs."""
    values = [raw.get("project_name"), raw.get("topology_justification")]
    for agent in raw.get("agents", []):
        values += [
            agent.get(k)
            for k in (
                "name",
                "role",
                "system_prompt",
                "user_prompt_template",
                "model_rationale",
            )
        ]
        values.append(agent.get("model", {}).get("id"))
    for tool in raw.get("tools", []):
        values += [tool.get("name"), tool.get("description")]
    for case in raw.get("eval_cases", []):
        values += [
            case.get("name"),
            case.get("rubric"),
            *case.get("input", {}).values(),
        ]
    lines = [ln.strip() for v in values if isinstance(v, str) for ln in v.splitlines()]
    return [ln for ln in lines if len(ln) >= MIN_SPEC_CONTENT_CHARS]


def example_spec_content(specs_dir: Path) -> list[tuple[str, str]]:
    """(fixture file, content string) from every valid fixture spec."""
    expectations = yaml.safe_load(
        (specs_dir / EXPECTATIONS_FILENAME).read_text(encoding="utf-8")
    )
    found = []
    for name, expected in expectations.items():
        if expected.get("valid"):
            raw = yaml.safe_load((specs_dir / name).read_text(encoding="utf-8"))
            found += [(name, value) for value in _spec_values(raw)]
    return found


def check_spec_content(env: CheckEnv) -> list[str]:
    code = "\n".join(p.read_text(encoding="utf-8") for p in code_files(env))
    return [
        f"[spec-agnostic] content of {name} found in template code: '{value[:40]}'"
        for name, value in example_spec_content(env.specs_dir)
        if value in code
    ]
