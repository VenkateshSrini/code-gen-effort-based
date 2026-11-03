import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from adaptive_planner.commands import CommandResult
from adaptive_planner.contract import IGNORED_DIRS, STUB_MARKER
from adaptive_planner.discovery import clear_cache
from adaptive_planner.errors import ConfigError, PlanValidationError, ProviderError
from adaptive_planner.naming import sanitize
from adaptive_planner.project_env import project_environment
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import GenerationResult
from adaptive_planner.schemas import (
    Framework,
    ModelRef,
    PlanRequest,
    Provider,
    ToolProposal,
)
from adaptive_planner.services import (
    generate_from_spec,
    generate_project,
    run_evaluation,
    run_project,
)
from adaptive_planner.services.state import StoredPlan, save_plan
from adaptive_planner.settings import Settings
from tests.conftest import ROOT
from tests.factories import agent_spec, fake_adapter, make_plan, write_models_file
from tests.template_factory import (
    FRAMEWORK,
    make_settings_for,
    make_template,
    write_manifest_for,
)

OPENAI, ANTHROPIC = Provider.openai, Provider.anthropic
REQUEST = PlanRequest(
    project_name="My Cool Project!",
    system_prompt="s",
    providers=[OPENAI],
    effort="medium",  # type: ignore[arg-type]
)
FAKE_KEY = "sk-test-secret-value"


class Recorder:
    """A fake command runner: records every call and answers with a fixed result."""

    def __init__(self, code: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.result = CommandResult(code, stdout, stderr)
        self.calls: list[list[str]] = []
        self.envs: list[Mapping[str, str]] = []

    def __call__(
        self,
        args: Sequence[str],
        cwd: Path,
        env: Mapping[str, str] | None,
        timeout: float,
    ) -> CommandResult:
        self.calls.append(list(args))
        self.envs.append(dict(env or {}))
        return self.result


class World:
    """A settings object, a verified fake template, models files and a saved plan."""

    def __init__(self, root: Path, **plan_overrides: object) -> None:
        clear_cache()
        self.settings: Settings = make_settings_for(root)
        self.settings = self.settings.model_copy(
            update={
                "openai_api_key": _secret(FAKE_KEY),
                "anthropic_api_key": _secret("other-secret"),
            }
        )
        self.template = make_template(self.settings.templates_dir)
        write_manifest_for(self.template)
        for provider, ids in (
            (OPENAI, ["fake-small-1", "fake-medium-1"]),
            (ANTHROPIC, ["fake-anth-1"]),
        ):
            write_models_file(self.settings, provider, [{"id": i} for i in ids])
        self.adapters: dict[Provider, Adapter] = {
            OPENAI: fake_adapter(OPENAI, ["fake-small-1", "fake-medium-1"]),
            ANTHROPIC: fake_adapter(ANTHROPIC, ["fake-anth-1"]),
        }
        values = {"project_name": REQUEST.project_name, **plan_overrides}
        self.plan = make_plan(**values)  # type: ignore[arg-type]
        save_plan(self.settings, StoredPlan(request=REQUEST, plan=self.plan))
        self.runner = Recorder()

    async def generate(self, approved: list[str] | None = None) -> GenerationResult:
        return await generate_project(
            self.settings,
            self.plan.plan_id,
            FRAMEWORK,
            approved or [],
            self.adapters,
            self.runner,
        )


def _secret(value: str) -> object:
    from pydantic import SecretStr

    return SecretStr(value)


def digest(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not IGNORED_DIRS & set(p.relative_to(root).parts)
    }


# ---- naming ----


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("My Cool Project!", "my-cool-project"),
        ("  --a__b..  ", "a__b"),
        ("Data  &  Reports 2026", "data-reports-2026"),
        ("name.with.dots", "name.with.dots"),
        ("Café Menu", "caf-menu"),
    ],
)
def test_sanitize(raw: str, expected: str) -> None:
    assert sanitize(raw) == expected


def test_sanitize_rejects_names_with_nothing_left() -> None:
    with pytest.raises(ConfigError, match="no letters or digits"):
        sanitize("!!! ---")


# ---- generation ----


async def test_output_is_the_template_plus_spec_and_nothing_else(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    before = digest(world.template)
    result = await world.generate()
    project = Path(result.project_dir)
    assert (
        project.name == "my-cool-project"
        and project.parent == world.settings.output_dir.resolve()
    )
    after, generated = digest(world.template), digest(project)
    assert after == before  # the template is never modified
    assert set(generated) - set(before) == {world.settings.spec_filename}
    assert {
        k: v for k, v in generated.items() if k in before
    } == before  # byte for byte
    assert result.framework is Framework.maf and result.stubbed_tools == []


async def test_stubs_for_approved_tools_and_nothing_calls_a_model(
    tmp_path: Path,
) -> None:
    proposal = ToolProposal(
        name="fresh_tool",
        description="Does something new.",
        input_schema={
            "type": "object",
            "properties": {"q": {"type": "string"}},
            "required": ["q"],
        },
        reason="needed",
    )
    world = World(
        tmp_path,
        agents=[agent_spec("a", tools=["fresh_tool"])],
        proposed_tools=[proposal],
    )
    result = await world.generate(approved=["fresh_tool"])
    stub = Path(result.project_dir) / "tools" / "fresh_tool.py"
    assert result.stubbed_tools == ["fresh_tool"] and STUB_MARKER in stub.read_text()
    compile(stub.read_text(), str(stub), "exec")
    spec_text = (Path(result.project_dir) / world.settings.spec_filename).read_text()
    assert "fresh_tool" in spec_text and "implementation: null" in spec_text
    # the fake adapters raise AssertionError if a chat client is ever built: none was


async def test_unapproved_proposed_tool_is_refused(tmp_path: Path) -> None:
    proposal = ToolProposal(
        name="fresh_tool", description="d", input_schema={}, reason="r"
    )
    world = World(
        tmp_path,
        agents=[agent_spec("a", tools=["fresh_tool"])],
        proposed_tools=[proposal],
    )
    with pytest.raises(ConfigError, match="not approved"):
        await world.generate()
    assert not world.settings.output_dir.exists()


async def test_checks_are_reported_honestly(tmp_path: Path) -> None:
    world = World(tmp_path)
    ok = await world.generate()
    assert ok.ok() and len(ok.checks) == 2 and "uv" in world.runner.calls[0][0]
    assert any("--validate-only" in c for c in world.runner.calls[1])
    assert any("run.py" in c for c in ok.commands) and ok.commands[0].startswith("cd ")

    failing = World(tmp_path / "b")
    failing.runner = Recorder(1, "", "credentials missing: OPENAI_API_KEY")
    bad = await failing.generate()
    assert not bad.ok() and "OPENAI_API_KEY" in bad.checks[1].detail


async def test_existing_output_folder_is_never_overwritten(tmp_path: Path) -> None:
    world = World(tmp_path)
    await world.generate()
    with pytest.raises(ConfigError, match="already exists"):
        await world.generate()


async def test_missing_manifest_version_mismatch_and_unsupported_provider(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    (world.template / "template.yaml").unlink()
    with pytest.raises(ConfigError, match="verify-template"):
        await world.generate()
    write_manifest_for(world.template, spec_version=2)
    with pytest.raises(ConfigError, match="spec_version"):
        await world.generate()
    write_manifest_for(world.template, providers=[ANTHROPIC])
    with pytest.raises(PlanValidationError, match="framework.provider"):
        await world.generate()


async def test_invalid_plan_is_refused(tmp_path: Path) -> None:
    world = World(tmp_path, agents=[agent_spec("a", model="not-listed")])
    with pytest.raises(PlanValidationError, match="model.ineligible"):
        await world.generate()


# ---- generate_from_spec ----

SPECS = ROOT / "contract_tests" / "specs"


async def test_generate_from_spec_validates_like_a_plan(tmp_path: Path) -> None:
    world = World(tmp_path)
    text = (SPECS / "single_agent.yaml").read_text(encoding="utf-8")
    result = await generate_from_spec(
        world.settings, text, "up.yaml", world.adapters, world.runner
    )
    assert Path(result.project_dir).name == "fixture-single" and result.ok()
    with pytest.raises(ConfigError, match="project_name"):
        await generate_from_spec(
            world.settings,
            (SPECS / "invalid" / "bare_no.yaml").read_text(),
            "x.yaml",
            world.adapters,
            world.runner,
        )
    ineligible = text.replace("fake-small-1", "unknown-model").replace(
        "Fixture Single", "Other"
    )
    with pytest.raises(PlanValidationError, match="model.ineligible"):
        await generate_from_spec(
            world.settings, ineligible, "y.yaml", world.adapters, world.runner
        )


# ---- the child process environment ----


def test_child_environment_has_only_what_the_spec_needs(tmp_path: Path) -> None:
    world = World(tmp_path)
    host = {
        "PATH": "/bin",
        "UV_CACHE_DIR": "/c",
        "ANTHROPIC_API_KEY": "host-secret",
        "RANDOM_VAR": "x",
        "AZURE_CLIENT_SECRET": "azure-secret",
        "AWS_PROFILE": "dev",
    }
    env = project_environment(world.settings, [OPENAI], environ=host)
    assert (
        env["OPENAI_API_KEY"] == FAKE_KEY
        and env["PATH"] == "/bin"
        and env["UV_CACHE_DIR"] == "/c"
    )
    assert "ANTHROPIC_API_KEY" not in env and "RANDOM_VAR" not in env
    assert (
        "AZURE_CLIENT_SECRET" not in env and "AWS_PROFILE" not in env
    )  # providers not used
    assert env["AGENT_MAX_REQUESTS"] == "10" and env["OTEL_CAPTURE_CONTENT"] == "false"
    foundry = project_environment(world.settings, [Provider.foundry], environ=host)
    assert (
        foundry["AZURE_CLIENT_SECRET"] == "azure-secret"
        and "OPENAI_API_KEY" not in foundry
    )
    judged = project_environment(
        world.settings, [OPENAI], ModelRef(provider=OPENAI, id="j-1"), host
    )
    assert (
        judged["EVAL_JUDGE_PROVIDER"] == "openai"
        and judged["EVAL_JUDGE_MODEL_ID"] == "j-1"
    )


# ---- run and evaluate ----


async def test_run_project_passes_credentials_in_memory_only(tmp_path: Path) -> None:
    world = World(tmp_path)
    await world.generate()
    runner = Recorder(0, "final text\n")
    result = await run_project(world.settings, world.plan.plan_id, "hello", runner)
    assert (
        result.output == "final text"
        and Path(result.output_file).read_text() == "final text"
    )
    args, env = runner.calls[0], runner.envs[0]
    assert "--input" in args and "hello" in args and "--otel-out" in args
    assert env["OPENAI_API_KEY"] == FAKE_KEY and "ANTHROPIC_API_KEY" not in env
    project = Path(result.output_file).parents[2]
    leaked = [
        p
        for p in project.rglob("*")
        if p.is_file() and FAKE_KEY in p.read_text(errors="ignore")
    ]
    assert leaked == []  # credentials were never written to disk


async def test_run_failures_are_short_and_redacted(tmp_path: Path) -> None:
    world = World(tmp_path)
    await world.generate()
    with pytest.raises(ProviderError) as info:
        await run_project(
            world.settings,
            world.plan.plan_id,
            "x",
            Recorder(1, "", f"401 for key {FAKE_KEY}"),
        )
    assert FAKE_KEY not in str(info.value) and "[redacted]" in str(info.value)
    with pytest.raises(ConfigError, match="credentials"):
        await run_project(
            world.settings,
            world.plan.plan_id,
            "x",
            Recorder(2, "", "Error: credentials missing"),
        )


async def test_run_needs_a_generated_project(tmp_path: Path) -> None:
    world = World(tmp_path)
    with pytest.raises(ConfigError, match="Generate the project first"):
        await run_project(world.settings, world.plan.plan_id, "x", Recorder())


async def test_run_evaluation_parses_the_summary_and_sets_the_judge(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    await world.generate()
    stdout = (
        "run_id=abc123\n"
        "evaluation=/p q/eval.json\n"
        "otel=/p q/otel.json\n"
        "pass_rate=0.500 threshold=0.800 passed=False\n"
    )
    runner = Recorder(1, stdout)  # exit 1 = low pass rate: a result, not an error
    result = await run_evaluation(
        world.settings, world.plan.plan_id, world.adapters, runner
    )
    assert (result.run_id, result.pass_rate, result.threshold, result.passed) == (
        "abc123",
        0.5,
        0.8,
        False,
    )
    assert result.evaluation_file == "/p q/eval.json"
    env = runner.envs[0]
    assert (
        env["EVAL_JUDGE_PROVIDER"] and env["EVAL_JUDGE_MODEL_ID"] == "fake-medium-1"
    )  # A6: strongest
    broken = Recorder(3, "", "boom")
    with pytest.raises(ProviderError):
        await run_evaluation(world.settings, world.plan.plan_id, world.adapters, broken)
