"""The generation gate (prompt section 20.3), run for real against the verified templates.

For each framework and each of the four example specs: generate a project with fake model
metadata (no LLM, no network use by the app), run the real offline checks inside it
(`uv sync --locked`, compileall, `run.py --validate-only`), run the topology and the
evaluation in-process with fake models and a fake judge, and confirm the generated tree
differs from the template only by the spec file and the tool stubs.

Slow (each project syncs its own environment), so it lives outside the default test paths:
    uv run python -m pytest gates -q
"""

import asyncio
import hashlib
import os
import subprocess
from pathlib import Path

import pytest
import yaml
from pydantic import SecretStr

from adaptive_planner.commands import run_isolated
from adaptive_planner.contract import ENV_SPECS_DIR, ENV_TEMPLATE_DIR, IGNORED_DIRS
from adaptive_planner.discovery import clear_cache
from adaptive_planner.schemas import Framework, Provider
from adaptive_planner.services import generate_from_spec
from adaptive_planner.settings import Settings, load_settings
from tests.factories import fake_adapter, write_models_file

ROOT = Path(__file__).resolve().parent.parent
SPECS = ROOT / "contract_tests" / "specs"
FIXTURES = [
    "single_agent.yaml",
    "orchestrator_workers.yaml",
    "pipeline.yaml",
    "parallel_merge.yaml",
]
# the contract-suite tests that run the topology, the evaluation and both JSON files
IN_PROCESS = "topology or run_script or eval_script"


def gate_settings(tmp_path: Path) -> Settings:
    """The real settings, with fake models, fake keys and output in a temporary folder."""
    (tmp_path / "models").mkdir()
    settings = load_settings().model_copy(
        update={
            "output_dir": tmp_path / "output",
            "state_dir": tmp_path / "state",
            "models_dir": tmp_path / "models",
            "openai_api_key": SecretStr("gate-fake-key"),
            "anthropic_api_key": SecretStr("gate-fake-key"),
            "command_timeout_seconds": 1800,
            "eval_min_cases": 2,  # the fixture specs have two cases each
        }
    )
    models = {
        Provider.openai: [
            {"id": "fake-small-1", "tier": "small", "rank": 1},
            {"id": "fake-medium-1", "tier": "medium", "rank": 2},
        ],
        Provider.anthropic: [{"id": "fake-anth-1", "tier": "small", "rank": 1}],
    }
    for provider, entries in models.items():
        write_models_file(settings, provider, entries)
    return settings


def tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not IGNORED_DIRS & set(p.relative_to(root).parts)
    }


def spec_text(name: str, framework: Framework) -> str:
    data = yaml.safe_load((SPECS / name).read_text(encoding="utf-8"))
    data["framework"] = framework.value
    return yaml.safe_dump(data, sort_keys=False)


@pytest.mark.parametrize("framework", list(Framework))
@pytest.mark.parametrize("fixture", FIXTURES)
def test_generated_project_passes_the_gate(
    framework: Framework, fixture: str, tmp_path: Path
) -> None:
    clear_cache()
    settings = gate_settings(tmp_path)
    adapters = {
        Provider.openai: fake_adapter(
            Provider.openai, ["fake-small-1", "fake-medium-1"]
        ),
        Provider.anthropic: fake_adapter(Provider.anthropic, ["fake-anth-1"]),
    }
    template = (settings.templates_dir / framework.value).resolve()
    before = tree(template)

    # 1. generate (fake adapters raise if any chat client is built: none must be)
    result = asyncio.run(
        generate_from_spec(
            settings, spec_text(fixture, framework), "spec.yaml", adapters, run_isolated
        )
    )
    project = Path(result.project_dir)
    failed = [f"{c.name}: {c.detail}" for c in result.checks if not c.passed]
    assert not failed, "\n".join(
        failed
    )  # compileall and run.py --validate-only, run for real

    # 2. the tree differs from the template only by the spec file and the tool stubs
    after = tree(project)
    extra = set(after) - set(before)
    assert extra == {
        settings.spec_filename,
        *(f"tools/{n}.py" for n in result.stubbed_tools),
    }
    assert {k: v for k, v in after.items() if k in before} == before
    assert tree(template) == before  # the template itself is untouched

    # 3. run the topology and the evaluation in-process with fake models and a fake judge
    env = {**os.environ, ENV_TEMPLATE_DIR: str(project), ENV_SPECS_DIR: str(SPECS)}
    suite = ROOT / "contract_tests" / framework.value
    command = [
        "uv",
        "run",
        "--locked",
        "python",
        "-m",
        "pytest",
        str(suite),
        "-q",
        "-p",
        "no:cacheprovider",
        "-k",
        IN_PROCESS,
    ]
    done = subprocess.run(  # argument list, no shell
        command,
        cwd=project,
        env={k: v for k, v in env.items() if k != "VIRTUAL_ENV"},
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    print(
        f"{framework.value}/{fixture}: generated, checks passed, in-process run and eval passed"
    )
