"""Publish a generated project to a new GitHub repository (section 16.5).

Only called after the user confirmed the exact repository name. The token travels in an
HTTP header (REST) and in git's environment-based config (push): never in a URL, a command
line, `.git/config`, a log or an error message.
"""

import base64
import logging
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from adaptive_planner.commands import Runner, run_isolated, tail
from adaptive_planner.contract import IGNORED_DIRS
from adaptive_planner.errors import ConfigError, PublishError
from adaptive_planner.naming import check_repo_name, repo_name
from adaptive_planner.project_env import base_environment
from adaptive_planner.redaction import redact
from adaptive_planner.results import PublishResult
from adaptive_planner.settings import ENV_FILE, Settings, require_publish_settings

logger = logging.getLogger(__name__)

GIT = "git"
ACCEPT = "application/vnd.github+json"  # GitHub's documented media type


def timestamp(settings: Settings, now: datetime) -> str:
    """The local time in TIMESTAMP_TZ, formatted with REPO_TIMESTAMP_FORMAT."""
    try:
        zone = ZoneInfo(settings.timestamp_tz)
    except ZoneInfoNotFoundError:
        raise ConfigError(
            f"TIMESTAMP_TZ '{settings.timestamp_tz}' is not a known time zone."
        ) from None
    return now.astimezone(zone).strftime(settings.repo_timestamp_format)


def preview_repo_name(
    settings: Settings,
    project_name: str,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> str:
    """The exact name the repository would get now. The UI shows it before the user confirms."""
    return repo_name(
        project_name, settings.repo_name_separator, timestamp(settings, now())
    )


def _secrets(settings: Settings) -> list[str]:
    token = settings.github_token.get_secret_value() if settings.github_token else ""
    return [token, _basic(settings)] if token else []


def _basic(settings: Settings) -> str:
    """Basic credentials GitHub accepts for git over HTTPS: any user name, the token as password."""
    token = settings.github_token.get_secret_value() if settings.github_token else ""
    return base64.b64encode(f"{settings.github_owner}:{token}".encode()).decode()


def _api_error(settings: Settings, response: httpx.Response) -> PublishError:
    if response.status_code == httpx.codes.UNAUTHORIZED:
        return PublishError("GitHub rejected the token (401). Check GITHUB_TOKEN.")
    if response.status_code == httpx.codes.FORBIDDEN:
        return PublishError(
            "The token is not allowed to create repositories (403). Check its permissions."
        )
    if response.status_code == httpx.codes.NOT_FOUND:
        return PublishError(
            f"GitHub did not find '{settings.github_owner}' or the token cannot see it (404)."
        )
    try:
        detail = str(response.json().get("message", ""))
    except ValueError:
        detail = ""
    return PublishError(
        redact(
            f"GitHub refused the request ({response.status_code}): {detail}",
            _secrets(settings),
        )
    )


async def _check_user_owner(settings: Settings, client: httpx.AsyncClient) -> None:
    """Creating a repo for the authenticated user cannot name another owner: check first."""
    response = await client.get("/user")
    if response.status_code != httpx.codes.OK:
        raise _api_error(settings, response)
    login = str(response.json().get("login", ""))
    if login.lower() != str(settings.github_owner).lower():
        raise PublishError(
            f"The token belongs to '{login}', but GITHUB_OWNER is '{settings.github_owner}'. "
            "Set GITHUB_OWNER_IS_ORG=true if it is an organization, or fix GITHUB_OWNER."
        )


async def create_repository(
    settings: Settings, name: str, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[str, str]:
    """Create an empty repository (no auto-init). Returns (clone URL, web URL)."""
    token = settings.github_token.get_secret_value() if settings.github_token else ""
    headers = {"Authorization": f"Bearer {token}", "Accept": ACCEPT}
    body = {
        "name": name,
        "private": settings.github_repo_visibility == "private",
        "auto_init": False,
    }
    try:
        async with httpx.AsyncClient(
            base_url=settings.github_api_base_url,
            headers=headers,
            timeout=settings.request_timeout_seconds,
            transport=transport,
        ) as client:
            if settings.github_owner_is_org:
                path = f"/orgs/{settings.github_owner}/repos"
            else:
                await _check_user_owner(settings, client)
                path = "/user/repos"
            response = await client.post(path, json=body)
    except httpx.HTTPError as error:
        raise PublishError(
            f"Could not reach GitHub ({type(error).__name__}). Check the network."
        ) from None
    if response.status_code != httpx.codes.CREATED:
        raise _api_error(settings, response)
    data = response.json()
    return str(data["clone_url"]), str(data["html_url"])


def git_environment(
    settings: Settings, clone_url: str, host: Mapping[str, str]
) -> dict[str, str]:
    """git's environment: author, no prompts, and the auth header as env-based config."""
    env = base_environment(host)
    name, email = str(settings.git_author_name), str(settings.git_author_email)
    env |= {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_TERMINAL_PROMPT": "0",
    }
    parts = urlsplit(clone_url)
    if parts.scheme in ("http", "https"):
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = f"http.{parts.scheme}://{parts.netloc}/.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {_basic(settings)}"
    return env


def _git(
    settings: Settings,
    run: Runner,
    args: list[str],
    folder: Path,
    env: Mapping[str, str],
) -> str:
    done = run([GIT, *args], folder, env, settings.command_timeout_seconds)
    if not done.ok:
        message = redact(tail(done.stderr or done.stdout, 4), _secrets(settings))
        logger.warning("git %s failed: %s", args[0], message)
        raise PublishError(f"git {args[0]} failed: {message}")
    return done.stdout


def forbidden_paths(settings: Settings, paths: list[str]) -> list[str]:
    """Staged paths that must never be published: .env, run outputs, environments, caches."""
    banned = IGNORED_DIRS | {settings.runs_dirname}
    return [p for p in paths if Path(p).name == ENV_FILE or banned & set(Path(p).parts)]


def _stage_and_commit(
    settings: Settings,
    run: Runner,
    folder: Path,
    env: Mapping[str, str],
    project_name: str,
) -> None:
    """Stage everything the .gitignore allows, refuse forbidden files, then commit."""
    branch = settings.git_default_branch
    if not (folder / ".git").exists():
        _git(settings, run, ["init", "-b", branch], folder, env)
    _git(settings, run, ["add", "-A"], folder, env)
    listing = _git(settings, run, ["diff", "--cached", "--name-only"], folder, env)
    staged = [p for p in listing.splitlines() if p]
    banned = forbidden_paths(settings, staged)
    if banned:
        raise PublishError(
            f"Refusing to publish: these files would be committed: {', '.join(banned)}."
        )
    if staged:
        message = ["commit", "-m", f"Initial commit: {project_name}"]
        _git(settings, run, message, folder, env)
    _git(
        settings, run, ["rev-parse", "HEAD"], folder, env
    )  # something must be committed


def commit_and_push(
    settings: Settings, folder: Path, clone_url: str, project_name: str, run: Runner
) -> None:
    env = git_environment(settings, clone_url, os.environ)
    _stage_and_commit(settings, run, folder, env, project_name)
    remotes = _git(settings, run, ["remote"], folder, env).split()
    verb = "set-url" if "origin" in remotes else "add"
    _git(settings, run, ["remote", verb, "origin", clone_url], folder, env)
    target = f"HEAD:refs/heads/{settings.git_default_branch}"
    _git(settings, run, ["push", "-u", "origin", target], folder, env)


async def publish_folder(
    settings: Settings,
    folder: Path,
    project_name: str,
    confirmed_name: str,
    transport: httpx.AsyncBaseTransport | None = None,
    run: Runner = run_isolated,
) -> PublishResult:
    """Create the repository `confirmed_name` and push `folder` to it."""
    require_publish_settings(settings)
    name = check_repo_name(confirmed_name)
    if not folder.exists():
        raise PublishError(f"{folder} does not exist. Generate the project first.")
    clone_url, html_url = await create_repository(settings, name, transport)
    try:
        commit_and_push(settings, folder, clone_url, project_name, run)
    except PublishError as error:
        raise PublishError(
            f"{error} The repository {html_url} was created but is empty: fix the problem and "
            "push again, or delete the repository."
        ) from None
    return PublishResult(
        repo_name=name,
        repo_url=html_url,
        owner=str(settings.github_owner),
        visibility=settings.github_repo_visibility,
        branch=settings.git_default_branch,
    )
