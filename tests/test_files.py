from pathlib import Path

import pytest

from adaptive_planner.errors import ConfigError
from adaptive_planner.files import load_models_file, load_policy, load_tool_registry
from tests.conftest import CONFIG, MODELS

POLICY_TEXT = (CONFIG / "policy.yaml").read_text()


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def test_shipped_files_load() -> None:
    policy = load_policy(CONFIG / "policy.yaml")
    for example in MODELS.glob("*.models.example"):
        assert load_models_file(example, policy)[0].input_price_per_mtok is None
    assert load_tool_registry(CONFIG / "tools.registry") == []


def test_policy_unknown_tier(tmp_path: Path) -> None:
    bad = POLICY_TEXT.replace("low: [small]", "low: [huge]", 1)
    with pytest.raises(ConfigError, match="unknown tier 'huge'"):
        load_policy(_write(tmp_path, "p.yaml", bad))


def test_policy_bad_regex(tmp_path: Path) -> None:
    bad = POLICY_TEXT.replace("'https?://'", "'('")
    with pytest.raises(ConfigError, match="does not compile"):
        load_policy(_write(tmp_path, "q.yaml", bad))


def test_models_file_errors(tmp_path: Path) -> None:
    policy = load_policy(CONFIG / "policy.yaml")
    good = (MODELS / "openai.models.example").read_text()
    with pytest.raises(ConfigError, match="unknown tier"):
        load_models_file(
            _write(tmp_path, "a", good.replace("tier: small", "tier: x")), policy
        )
    entry = good.split("models:\n")[1]
    with pytest.raises(ConfigError, match="duplicate model id"):
        load_models_file(_write(tmp_path, "b", good + entry), policy)
    with pytest.raises(ConfigError, match="rank"):
        load_models_file(
            _write(tmp_path, "c", good.replace("    rank: 1\n", "")), policy
        )
    with pytest.raises(ConfigError, match="rank"):
        load_models_file(
            _write(tmp_path, "d", good.replace("rank: 1", "rank: high")), policy
        )


def _tool(impl: str | None) -> str:
    text = "tools:\n  - name: t\n    description: d\n    input_schema: {}\n"
    return text + (f"    implementation: '{impl}'\n" if impl else "")


def test_tool_registry_importable(tmp_path: Path) -> None:
    assert (
        load_tool_registry(_write(tmp_path, "ok", _tool("os.path:join")))[0].name == "t"
    )
    with pytest.raises(ConfigError, match="cannot import"):
        load_tool_registry(_write(tmp_path, "b1", _tool("no_such_mod_xyz:f")))
    with pytest.raises(ConfigError, match="no callable"):
        load_tool_registry(_write(tmp_path, "b2", _tool("os.path:nope")))
    with pytest.raises(ConfigError, match="implementation"):
        load_tool_registry(_write(tmp_path, "b3", _tool(None)))
