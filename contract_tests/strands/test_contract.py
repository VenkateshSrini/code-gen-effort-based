"""Runs the shared contract suite against the Strands template, plus Strands-only checks."""

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import strands

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contract_suite import *
from contract_suite import VALID, module, prepared_spec


@pytest.mark.parametrize("name", VALID)
def test_no_agent_is_ever_created_without_an_explicit_model(
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    install_fake_models: Callable[[str], Any],
) -> None:
    """Strands defaults to Bedrock when no model is given: that must never happen."""
    install_fake_models("fake output")
    seen: list[Any] = []
    original = strands.Agent.__init__

    def recording_init(self: Any, *args: Any, **kwargs: Any) -> None:
        seen.append(kwargs.get("model", args[0] if args else None))
        original(self, *args, **kwargs)

    monkeypatch.setattr(strands.Agent, "__init__", recording_init)
    spec = module("spec_model").load_spec(prepared_spec(name, "strands", tmp_path))
    asyncio.run(module("agents").run_topology(spec, spec.eval_cases[0].input))
    assert len(seen) == len(spec.agents)
    assert all(model is not None for model in seen)
