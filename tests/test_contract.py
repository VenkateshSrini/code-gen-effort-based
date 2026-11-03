import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from adaptive_planner.contract import (
    CONTRACT_FILENAME,
    MODULES,
    RUNTIME_VARIABLES,
    contract_json,
    credential_variables,
    is_allowed_path,
    render_contract,
    required_files,
)
from adaptive_planner.errors import ConfigError
from adaptive_planner.manifest import (
    TemplateManifest,
    manifest_path,
    read_manifest,
    write_manifest,
)
from adaptive_planner.results import export_json_schemas
from adaptive_planner.schemas import Framework, Provider
from tests.conftest import ROOT

PKG = "demo_pkg"


def test_required_files_cover_every_contract_module() -> None:
    files = required_files(PKG)
    for module in MODULES:
        assert f"src/{PKG}/{module}.py" in files
    assert {"run.py", "eval.py", "uv.lock", "tools/__init__.py", ".env.example"} <= set(
        files
    )
    assert "template.yaml" not in files  # only written after verification


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("pyproject.toml", True),
        ("template.yaml", True),
        (f"src/{PKG}/agents.py", True),
        (f"src/{PKG}/extra_helper.py", True),
        (f"src/{PKG}/py.typed", True),
        ("tools/__init__.py", True),
        ("tests/test_x.py", True),
        ("run.py", True),
        ("plan.json", False),
        ("spec.yaml", False),
        (".env", False),
        ("tools/search.py", False),
        ("requirements.txt", False),
        ("src/other_pkg/x.py", False),
        ("tests/data.json", False),
    ],
)
def test_allowed_paths(path: str, allowed: bool) -> None:
    assert is_allowed_path(path, PKG) is allowed


def test_credential_variables_come_from_adapters() -> None:
    variables = credential_variables()
    assert set(variables) == set(Provider)
    assert "OPENAI_API_KEY" in variables[Provider.openai]
    assert "AWS_REGION" in variables[Provider.bedrock]
    assert all(name == name.upper() for names in variables.values() for name in names)


def test_render_contract_mentions_everything() -> None:
    text = render_contract(PKG)
    assert all(v in text for v in RUNTIME_VARIABLES)
    assert "run_topology(spec, user_input)" in text and "OPENAI_API_KEY" in text


# ---- manifest ----


def manifest() -> TemplateManifest:
    return TemplateManifest(
        framework=Framework.maf,
        spec_version=1,
        supported_providers=[Provider.openai, Provider.anthropic],
        verified_at="2026-11-02T00:00:00+00:00",
    )


def test_manifest_round_trip(tmp_path: Path) -> None:
    write_manifest(tmp_path, manifest())
    assert manifest_path(tmp_path).exists()
    assert read_manifest(tmp_path) == manifest()


def test_app_refuses_template_without_manifest(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="verify-template"):
        read_manifest(tmp_path)


def test_invalid_manifest_is_rejected(tmp_path: Path) -> None:
    manifest_path(tmp_path).write_text("framework: maf\nspec_version: one\n")
    with pytest.raises(ConfigError, match="spec_version"):
        read_manifest(tmp_path)
    with pytest.raises(ValidationError):
        TemplateManifest.model_validate({"framework": "nope"})


def test_committed_contract_files_are_in_sync() -> None:
    root = ROOT / "contract_tests"
    assert (root / CONTRACT_FILENAME).read_text(encoding="utf-8") == contract_json()
    for name, schema in export_json_schemas().items():
        committed = json.loads((root / name).read_text(encoding="utf-8"))
        assert committed == json.loads(json.dumps(schema)), name
