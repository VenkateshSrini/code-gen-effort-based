import pytest
from pydantic import ValidationError

from adaptive_planner.results import export_json_schemas
from adaptive_planner.schemas import Estimate, ModelRef, ToolSpec


def test_unknown_key_rejected() -> None:
    with pytest.raises(ValidationError):
        ModelRef.model_validate({"provider": "openai", "id": "x", "extra": 1})


def test_bare_no_is_not_a_string() -> None:
    with pytest.raises(ValidationError):
        ModelRef.model_validate({"provider": "openai", "id": False})


def test_estimate_must_be_positive_int() -> None:
    with pytest.raises(ValidationError):
        Estimate(calls_per_run=0, input_tokens_per_call=1, output_tokens_per_call=1)
    with pytest.raises(ValidationError):
        Estimate.model_validate(
            {
                "calls_per_run": 1.0,
                "input_tokens_per_call": 1,
                "output_tokens_per_call": 1,
            }
        )


def test_tool_name_snake_case() -> None:
    with pytest.raises(ValidationError):
        ToolSpec(name="BadName", description="d", input_schema={})


def test_schema_export() -> None:
    assert set(export_json_schemas()) == {
        "spec.schema.json",
        "eval_report.schema.json",
        "otel_dump.schema.json",
    }
