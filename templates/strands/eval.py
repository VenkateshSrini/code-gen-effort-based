"""Evaluate the agents of a spec: `uv run python eval.py --spec <file>`."""

import sys

from agent_project.cli import eval_cli

if __name__ == "__main__":
    result = eval_cli(sys.argv[1:])
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    sys.exit(result.exit_code)
