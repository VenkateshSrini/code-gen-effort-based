"""Keep the documentation in step with the code (prompt section 21)."""

import re

import pytest

from adaptive_planner.settings import Settings
from tests.conftest import ROOT
from tests.test_api import client
from tests.test_settings import ENV_EXAMPLE

DOCS = ROOT / "docs"
REQUIRED = [
    "README", "USER_GUIDE", "CONFIGURATION", "SPEC_FORMAT", "API_REFERENCE", "ARCHITECTURE",
    "MODEL_SELECTION", "FRAMEWORKS", "EVALUATION", "DEVELOPER_GUIDE", "DECISIONS",
]  # fmt: skip
PLACEHOLDERS = re.compile(
    r"\b(TODO|TBD|FIXME)\b|<placeholder>|lorem ipsum", re.IGNORECASE
)
LINK = re.compile(r"\]\(([A-Za-z_]+\.md)(#[^)]*)?\)")


def text(name: str) -> str:
    return (DOCS / f"{name}.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", REQUIRED)
def test_every_required_document_exists_with_a_contents_list(name: str) -> None:
    body = text(name)
    assert name == "DECISIONS" or "## Contents" in body, (
        f"{name}.md needs a table of contents"
    )
    assert not PLACEHOLDERS.search(body), f"{name}.md has a placeholder"


def test_the_readme_indexes_every_document() -> None:
    readme = text("README")
    for name in REQUIRED:
        assert name == "README" or f"({name}.md)" in readme, name


def test_links_between_documents_resolve() -> None:
    for path in DOCS.glob("*.md"):
        for target, _ in LINK.findall(path.read_text(encoding="utf-8")):
            assert (DOCS / target).exists(), f"{path.name} links to missing {target}"


def test_configuration_documents_every_variable() -> None:
    body = text("CONFIGURATION")
    for field in Settings.model_fields:
        assert f"`{field.upper()}`" in body, (
            f"{field.upper()} is not in CONFIGURATION.md"
        )
    assert ENV_EXAMPLE.exists()


def test_api_reference_documents_every_route(settings: Settings) -> None:
    body = text("API_REFERENCE")
    schema = client(settings).get("/openapi.json").json()
    routes = [(m.upper(), p) for p, ops in schema["paths"].items() for m in ops]
    missing = [f"{m} {p}" for m, p in routes if f"### `{m} {p}`" not in body]
    assert not missing, f"missing from API_REFERENCE.md: {missing}"
    documented = re.findall(r"^### `([A-Z]+) (/\S*)`", body, flags=re.MULTILINE)
    assert sorted(documented) == sorted(
        routes
    )  # nothing documented that does not exist


def test_documented_commands_use_uv_only() -> None:
    everything = "\n".join(text(n) for n in REQUIRED)
    commands = "\n".join(re.findall(r"```\w*\n(.*?)```", everything, flags=re.DOTALL))
    assert "uv run" in commands and "uv sync --locked" in commands
    assert not re.search(
        r"\b(pip|pipenv|poetry|virtualenv)\b|requirements\.txt", commands
    )
