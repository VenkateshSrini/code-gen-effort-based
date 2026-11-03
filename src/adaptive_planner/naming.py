"""Project folder and repository naming (section 16.5, step 1)."""

import re

from adaptive_planner.errors import ConfigError

_UNSUPPORTED = re.compile(r"[^a-z0-9_.-]+")
_REPEATED_DASH = re.compile(r"-{2,}")


def sanitize(project_name: str) -> str:
    """Lowercase; spaces and unsupported characters become '-'; repeats collapse; the ends
    are trimmed of '-' and '.'. Allowed: letters, digits, '-', '_', '.'.

    Raises ConfigError if nothing is left (for example a name of only symbols).
    """
    name = _REPEATED_DASH.sub("-", _UNSUPPORTED.sub("-", project_name.strip().lower()))
    name = name.strip("-.")
    if not name:
        raise ConfigError(
            f"The project name '{project_name}' has no letters or digits to build a folder "
            "or repository name from. Use a name with at least one letter or digit."
        )
    return name


# GitHub's limits (docs.github.com, "Creating a new repository", verified 2026-11-03): at most
# 100 characters; ASCII letters, digits, '.', '-', '_'. A name ending in '.wiki' is refused
# and a trailing '.git' is stripped, so neither suffix is allowed here.
REPO_NAME_MAX_LENGTH = 100
FORBIDDEN_REPO_SUFFIXES = (".git", ".wiki")
_REPO_CHARACTERS = re.compile(r"^[A-Za-z0-9._-]+$")
_TAIL_CHARACTERS = re.compile(r"^[A-Za-z0-9._-]*$")


def check_repo_name(name: str) -> str:
    """Validate a final repository name (as confirmed by the user). Returns it unchanged."""
    if not _REPO_CHARACTERS.match(name) or len(name) > REPO_NAME_MAX_LENGTH:
        raise ConfigError(
            f"'{name}' is not a valid repository name: use at most {REPO_NAME_MAX_LENGTH} "
            "ASCII letters, digits, '.', '-' or '_'."
        )
    if name.lower().endswith(FORBIDDEN_REPO_SUFFIXES):
        raise ConfigError(
            f"A repository name cannot end in {' or '.join(FORBIDDEN_REPO_SUFFIXES)}."
        )
    return name


def repo_name(project_name: str, separator: str, stamp: str) -> str:
    """`sanitize(name) + separator + timestamp`. The name part is truncated, never the stamp."""
    tail = separator + stamp
    if not _TAIL_CHARACTERS.match(tail):
        raise ConfigError(
            "REPO_NAME_SEPARATOR and REPO_TIMESTAMP_FORMAT must produce only ASCII letters, "
            f"digits, '.', '-' or '_' (got '{tail}')."
        )
    room = REPO_NAME_MAX_LENGTH - len(tail)
    base = sanitize(project_name)[: max(room, 0)].rstrip("-.")
    if not base:
        raise ConfigError(
            "The timestamp part alone fills the repository name; shorten the format."
        )
    return check_repo_name(base + tail)
