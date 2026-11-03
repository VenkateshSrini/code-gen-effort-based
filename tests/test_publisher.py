import json
import subprocess
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from adaptive_planner.commands import CommandResult, run_isolated
from adaptive_planner.errors import ConfigError, PublishError
from adaptive_planner.naming import REPO_NAME_MAX_LENGTH, check_repo_name, repo_name
from adaptive_planner.publisher import (
    create_repository,
    forbidden_paths,
    git_environment,
    preview_repo_name,
    timestamp,
)
from adaptive_planner.schemas import Effort, PlanRequest, Provider
from adaptive_planner.services import publish_project
from adaptive_planner.services.state import StoredPlan, save_plan
from adaptive_planner.settings import Settings
from tests.conftest import make_settings
from tests.factories import make_plan

TOKEN = "tok-secret-value-123"
NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
STAMP = "031126120000"
REQUEST = PlanRequest(
    project_name="Demo App",
    system_prompt="s",
    providers=[Provider.openai],
    effort=Effort.medium,
)


def publish_settings(root: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "github_token": SecretStr(TOKEN),
        "github_owner": "octo",
        "github_owner_is_org": False,
        "git_author_name": "Test Author",
        "git_author_email": "author@example.invalid",
    }
    return make_settings(root, **{**values, **overrides})


def bare_repo(root: Path) -> Path:
    path = root / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(path)],
        check=True,
        capture_output=True,
    )
    return path


class Github:
    """A mocked GitHub API. Records requests; `clone_url` is where the push will go."""

    def __init__(
        self, clone_url: str, login: str = "octo", create_status: int = 201
    ) -> None:
        self.clone_url, self.login, self.create_status = clone_url, login, create_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": self.login})
        if self.create_status == 201:
            body = {
                "clone_url": self.clone_url,
                "html_url": "https://github.example/octo/x",
            }
            return httpx.Response(201, json=body)
        return httpx.Response(
            self.create_status, json={"message": "Repository creation failed."}
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    def posts(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST"]


def make_project(settings: Settings, with_gitignore: bool = True) -> Path:
    folder = settings.output_dir / "demo-app"
    for rel, text in {
        "README.md": "readme",
        "src/app.py": "x = 1",
        ".env": f"SECRET={TOKEN}",
        "runs/r1/out.txt": "output",
        ".venv/lib.txt": "env",
    }.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    if with_gitignore:
        (folder / ".gitignore").write_text(".env\n.venv/\nruns/\n__pycache__/\n")
    save_plan(
        settings, StoredPlan(request=REQUEST, plan=make_plan(project_name="Demo App"))
    )
    return folder


def git_out(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


# ---- naming ----


def test_timestamp_uses_the_configured_zone_and_format(tmp_path: Path) -> None:
    assert timestamp(publish_settings(tmp_path), NOW) == STAMP
    kolkata = publish_settings(tmp_path, timestamp_tz="Asia/Kolkata")
    assert timestamp(kolkata, NOW) == "031126173000"
    with pytest.raises(ConfigError, match="time zone"):
        timestamp(publish_settings(tmp_path, timestamp_tz="Mars/Base"), NOW)


def test_repo_name_keeps_the_timestamp_and_the_limit() -> None:
    name = repo_name("A" * 150, "-", STAMP)
    assert len(name) == REPO_NAME_MAX_LENGTH and name.endswith(f"-{STAMP}")
    assert repo_name("My Demo!", "", STAMP) == f"my-demo{STAMP}"
    with pytest.raises(ConfigError, match="no letters or digits"):
        repo_name("***", "-", STAMP)
    with pytest.raises(ConfigError, match="SEPARATOR"):
        repo_name("demo", "/", STAMP)


def test_preview_is_deterministic_with_an_injected_clock(tmp_path: Path) -> None:
    settings = publish_settings(tmp_path)
    assert preview_repo_name(settings, "Demo App", lambda: NOW) == f"demo-app-{STAMP}"


@pytest.mark.parametrize(
    "bad", ["", "has space", "x" * 101, "name.git", "name.WIKI", "café"]
)
def test_confirmed_names_are_validated(bad: str) -> None:
    with pytest.raises(ConfigError):
        check_repo_name(bad)


# ---- the GitHub API ----


async def test_user_repository_is_created_after_checking_the_owner(
    tmp_path: Path,
) -> None:
    github = Github("https://github.example/octo/x.git")
    clone, web = await create_repository(
        publish_settings(tmp_path), "demo-x", github.transport
    )
    assert (clone, web) == (
        "https://github.example/octo/x.git",
        "https://github.example/octo/x",
    )
    assert [r.url.path for r in github.requests] == ["/user", "/user/repos"]
    post = github.posts()[0]
    assert json.loads(post.content) == {
        "name": "demo-x",
        "private": True,
        "auto_init": False,
    }
    assert post.headers["authorization"] == f"Bearer {TOKEN}"


async def test_organization_repository_uses_the_org_endpoint_and_visibility(
    tmp_path: Path,
) -> None:
    github = Github("https://github.example/acme/x.git")
    settings = publish_settings(
        tmp_path,
        github_owner="acme",
        github_owner_is_org=True,
        github_repo_visibility="public",
    )
    await create_repository(settings, "demo-x", github.transport)
    assert [r.url.path for r in github.requests] == ["/orgs/acme/repos"]
    assert json.loads(github.posts()[0].content)["private"] is False


async def test_wrong_owner_is_caught_before_anything_is_created(tmp_path: Path) -> None:
    github = Github("https://github.example/x.git", login="someone-else")
    with pytest.raises(PublishError, match="someone-else.*octo"):
        await create_repository(publish_settings(tmp_path), "demo-x", github.transport)
    assert github.posts() == []


@pytest.mark.parametrize(
    ("status", "words"), [(403, "not allowed"), (404, "did not find"), (422, "refused")]
)
async def test_api_errors_are_clear_and_never_contain_the_token(
    tmp_path: Path, status: int, words: str
) -> None:
    github = Github("x", create_status=status)
    settings = publish_settings(tmp_path, github_owner_is_org=True)
    with pytest.raises(PublishError, match=words) as info:
        await create_repository(settings, "demo-x", github.transport)
    assert TOKEN not in str(info.value)


async def test_unauthorized_and_network_failures(tmp_path: Path) -> None:
    unauthorized = httpx.MockTransport(lambda request: httpx.Response(401, json={}))
    with pytest.raises(PublishError, match="rejected the token"):
        await create_repository(publish_settings(tmp_path), "n", unauthorized)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(PublishError, match="Could not reach GitHub"):
        await create_repository(
            publish_settings(tmp_path), "n", httpx.MockTransport(down)
        )


# ---- git ----


def test_git_credentials_live_only_in_the_environment(tmp_path: Path) -> None:
    settings = publish_settings(tmp_path)
    env = git_environment(
        settings, "https://github.example/octo/x.git", {"PATH": "/bin", "OTHER": "1"}
    )
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.example/.extraHeader"
    assert env["GIT_CONFIG_VALUE_0"].startswith("Authorization: Basic ")
    assert TOKEN not in env["GIT_CONFIG_VALUE_0"]  # base64, not plain
    assert env["GIT_AUTHOR_EMAIL"] == "author@example.invalid" and "OTHER" not in env
    local = git_environment(settings, str(tmp_path / "x.git"), {})
    assert "GIT_CONFIG_COUNT" not in local


def test_forbidden_paths(tmp_path: Path) -> None:
    settings = publish_settings(tmp_path)
    paths = [
        "README.md",
        ".env",
        "runs/a/out.txt",
        ".venv/x",
        "src/__pycache__/m.pyc",
        "sub/.env",
    ]
    assert forbidden_paths(settings, paths) == paths[1:]


async def test_publish_pushes_a_clean_commit_and_leaves_no_token_on_disk(
    tmp_path: Path,
) -> None:
    settings = publish_settings(tmp_path)
    folder, bare = make_project(settings), bare_repo(tmp_path)
    github, seen = Github(bare.as_posix()), []

    def recording(
        args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, timeout: float
    ) -> CommandResult:
        seen.append(" ".join(args))
        return run_isolated(args, cwd, env, timeout)

    plan_id = "p1"
    result = await publish_project(
        settings, plan_id, f"demo-app-{STAMP}", github.transport, recording
    )
    assert (
        result.repo_name == f"demo-app-{STAMP}"
        and result.visibility == "private"
        and result.branch == "main"
    )
    files = git_out(
        "--git-dir", str(bare), "ls-tree", "-r", "--name-only", "main", cwd=tmp_path
    ).split()
    assert sorted(files) == [
        ".gitignore",
        "README.md",
        "src/app.py",
    ]  # no .env, runs/, .venv
    assert (
        git_out("log", "-1", "--format=%an|%ae", cwd=folder).strip()
        == "Test Author|author@example.invalid"
    )
    assert git_out("remote", "get-url", "origin", cwd=folder).strip() == bare.as_posix()
    assert not any(TOKEN in line for line in seen)  # never on a command line
    leaked = [
        p
        for p in folder.rglob("*")
        if p.is_file() and TOKEN in p.read_text(errors="ignore")
    ]
    assert [p.name for p in leaked] == [
        ".env"
    ]  # only the user's own ignored .env mentions it
    assert TOKEN not in (folder / ".git" / "config").read_text()


async def test_publish_refuses_files_that_must_not_be_committed(tmp_path: Path) -> None:
    settings = publish_settings(tmp_path)
    make_project(settings, with_gitignore=False)
    github = Github(bare_repo(tmp_path).as_posix())
    with pytest.raises(PublishError, match="Refusing to publish.*\\.env") as info:
        await publish_project(settings, "p1", f"demo-app-{STAMP}", github.transport)
    assert "created but is empty" in str(info.value)


async def test_a_failing_push_says_so_and_hides_the_token(tmp_path: Path) -> None:
    settings = publish_settings(tmp_path)
    make_project(settings)
    github = Github((tmp_path / "does-not-exist.git").as_posix())
    with pytest.raises(PublishError, match="git push failed") as info:
        await publish_project(settings, "p1", f"demo-app-{STAMP}", github.transport)
    assert TOKEN not in str(info.value) and "created but is empty" in str(info.value)


async def test_publish_needs_settings_a_valid_name_and_a_project(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError, match="GITHUB_TOKEN"):
        await publish_project(make_settings(tmp_path), "p1", "demo", None)
    settings = publish_settings(tmp_path)
    save_plan(
        settings, StoredPlan(request=REQUEST, plan=make_plan(project_name="Demo App"))
    )
    with pytest.raises(ConfigError, match="not a valid repository name"):
        await publish_project(settings, "p1", "bad name", None)
    with pytest.raises(PublishError, match="Generate the project first"):
        await publish_project(settings, "p1", "demo-app", None)
