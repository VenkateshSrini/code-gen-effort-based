"""The one place external commands (uv, git, pytest, ...) are run. Never uses a shell."""

import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_RETURNCODE = 124  # same value the `timeout` utility uses


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


# (args, cwd, extra environment, timeout seconds) -> result. Tests pass a fake.
Runner = Callable[[Sequence[str], Path, Mapping[str, str] | None, float], CommandResult]


def run_command(
    args: Sequence[str],
    cwd: Path,
    env: Mapping[str, str] | None,
    timeout: float,
) -> CommandResult:
    """Run an argument list (no shell). `env` is added to the current environment."""
    return _execute(args, cwd, {**os.environ, **(env or {})}, timeout)


def run_isolated(
    args: Sequence[str],
    cwd: Path,
    env: Mapping[str, str] | None,
    timeout: float,
) -> CommandResult:
    """Like `run_command`, but `env` IS the whole environment: nothing else is inherited.

    Used for generated projects, so secrets of other providers never reach them.
    """
    return _execute(args, cwd, dict(env or {}), timeout)


def _execute(
    args: Sequence[str], cwd: Path, full_env: dict[str, str], timeout: float
) -> CommandResult:
    full_env.pop("VIRTUAL_ENV", None)  # a child project must use its own environment
    try:
        done = subprocess.run(  # argument list, never a shell
            list(args),
            cwd=cwd,
            env=full_env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return CommandResult(
            TIMEOUT_RETURNCODE, "", f"timed out after {timeout} seconds"
        )
    except OSError as error:
        return CommandResult(127, "", f"cannot start '{args[0]}': {error}")
    return CommandResult(done.returncode, done.stdout, done.stderr)


def tail(text: str, lines: int = 12) -> str:
    """The last few lines of command output, for failure messages."""
    return "\n".join(text.strip().splitlines()[-lines:])
