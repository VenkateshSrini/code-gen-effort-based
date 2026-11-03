"""Run the agents of a spec: `uv run python run.py --spec <file> --input <text>`."""

import sys

from agent_project.cli import run_cli

if __name__ == "__main__":
    result = run_cli(sys.argv[1:])
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    sys.exit(result.exit_code)
