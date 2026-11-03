"""Shared fixtures and factories."""

from pathlib import Path
from typing import Any

import pytest

from adaptive_planner.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
MODELS = ROOT / "models"


def settings_values(root: Path) -> dict[str, Any]:
    """Valid settings values; paths point at real files under `root`."""
    for name in ("models", "templates", "contract_tests"):
        (root / name).mkdir(exist_ok=True)
    (root / "policy.yaml").write_text((CONFIG / "policy.yaml").read_text())
    (root / "tools.registry").write_text("tools: []")
    (root / "prompt.txt").write_text("prompt")
    return {
        "app_env": "local",
        "api_host": "127.0.0.1",
        "api_port": 8000,
        "ui_mount_path": "/ui",
        "log_level": "INFO",
        "state_dir": root / "state",
        "output_dir": root / "output",
        "models_dir": root / "models",
        "templates_dir": root / "templates",
        "contract_tests_dir": root / "contract_tests",
        "spec_filename": "spec.yaml",
        "spec_format": "yaml",
        "policy_path": root / "policy.yaml",
        "tools_registry_path": root / "tools.registry",
        "planner_prompt_path": root / "prompt.txt",
        "default_providers": ["openai"],
        "default_effort": "medium",
        "plan_max_retries": 2,
        "list_models_timeout_seconds": 5,
        "request_timeout_seconds": 30,
        "models_cache_ttl_seconds": 60,
        "agent_max_requests": 10,
        "planner_provider": "openai",
        "template_max_file_lines": 300,
        "template_max_function_lines": 40,
        "template_duplicate_min_lines": 8,
        "command_timeout_seconds": 60,
        "github_api_base_url": "https://github.invalid",
        "github_repo_visibility": "private",
        "repo_name_separator": "-",
        "repo_timestamp_format": "%d%m%y%H%M%S",
        "timestamp_tz": "UTC",
        "git_default_branch": "main",
        "eval_min_cases": 2,
        "eval_pass_threshold": 0.8,
        "eval_repetitions": 1,
        "runs_dirname": "runs",
        "eval_results_filename": "eval.json",
        "otel_traces_filename": "otel.json",
        "otel_capture_content": False,
    }


def make_settings(root: Path, **overrides: Any) -> Settings:
    values = {**settings_values(root), **overrides}
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]  # test factory


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)
