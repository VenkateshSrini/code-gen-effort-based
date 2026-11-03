from pathlib import Path

import pytest

from adaptive_planner.discovery import clear_cache
from adaptive_planner.errors import ConfigError, PlanValidationError
from adaptive_planner.files import load_eval_cases
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import Effort, PlanRequest, Provider
from adaptive_planner.services import create_plan
from adaptive_planner.settings import Settings
from tests.conftest import make_settings
from tests.factories import draft, fake_adapter, write_models_file
from tests.fakes import FakeChatClient

OPENAI = Provider.openai
REQUEST = PlanRequest(
    project_name="demo",
    system_prompt="Summarize articles.",
    providers=[OPENAI],
    effort=Effort.medium,
)
CASE = "- name: {name}\n  input: {{{key}: hello}}\n  rubric: ok\n  kinds: [output_rubric]\n"


def write_cases(tmp_path: Path, *cases: tuple[str, str]) -> Path:
    path = tmp_path / "cases.yaml"
    path.write_text("".join(CASE.format(name=n, key=k) for n, k in cases))
    return path


def test_load_valid_cases(tmp_path: Path) -> None:
    cases = load_eval_cases(write_cases(tmp_path, ("a", "task"), ("b", "task")))
    assert [c.name for c in cases] == ["a", "b"] and cases[0].input == {"task": "hello"}


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unique"):
        load_eval_cases(write_cases(tmp_path, ("a", "task"), ("a", "task")))
    not_a_list = tmp_path / "x.yaml"
    not_a_list.write_text("name: a\n")
    with pytest.raises(ConfigError, match="YAML list"):
        load_eval_cases(not_a_list)
    bad = tmp_path / "y.yaml"
    bad.write_text("- name: a\n  input: {task: x}\n  kinds: [nonsense]\n")
    with pytest.raises(ConfigError, match="kinds"):
        load_eval_cases(bad)


def setup(
    tmp_path: Path, cases_file: Path
) -> tuple[Settings, dict[Provider, Adapter], FakeChatClient]:
    clear_cache()
    settings = make_settings(tmp_path, openai_api_key="k", eval_cases_path=cases_file)
    write_models_file(settings, OPENAI, [{"id": "fake-small-1", "in": 1, "out": 2}])
    client = FakeChatClient([draft().model_dump_json()])
    return (
        settings,
        {OPENAI: fake_adapter(OPENAI, ["fake-small-1"], client=client)},
        client,
    )


async def test_extra_cases_are_told_to_planner_and_merged(tmp_path: Path) -> None:
    settings, adapters, client = setup(
        tmp_path, write_cases(tmp_path, ("mine", "task"))
    )
    plan = await create_plan(settings, REQUEST, adapters)
    assert [c.name for c in plan.eval_cases] == ["case1", "case2", "mine"]
    assert '"name":"mine"' in client.calls[0][-1].text


async def test_clashing_names_are_rejected(tmp_path: Path) -> None:
    settings, adapters, _ = setup(tmp_path, write_cases(tmp_path, ("case1", "task")))
    with pytest.raises(ConfigError, match="case1"):
        await create_plan(settings, REQUEST, adapters)


async def test_cases_with_wrong_input_keys_fail_validation(tmp_path: Path) -> None:
    settings, adapters, _ = setup(
        tmp_path, write_cases(tmp_path, ("mine", "other_key"))
    )
    with pytest.raises(PlanValidationError, match="eval.inputs"):
        await create_plan(settings, REQUEST, adapters)
    assert not settings.state_dir.exists() or not list(settings.state_dir.iterdir())
