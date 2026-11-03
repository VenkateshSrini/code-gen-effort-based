from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from adaptive_planner.api import GENERIC_ERROR, create_app
from adaptive_planner.errors import (
    ConfigError,
    PlanNotFoundError,
    PlanValidationError,
    ProviderError,
    PublishError,
    UnsupportedProviderError,
)
from adaptive_planner.schemas import (
    Effort,
    Plan,
    PlanRequest,
    Provider,
)
from adaptive_planner.service_set import Services
from adaptive_planner.settings import Settings
from tests.fake_services import PLAN, fake_services


def client(settings: Settings, services: Services | None = None) -> TestClient:
    return TestClient(
        create_app(settings, services or fake_services()), raise_server_exceptions=False
    )


def test_every_route_calls_its_service(settings: Settings) -> None:
    api = client(settings)
    plan_json = PLAN.model_dump(mode="json")
    request = PlanRequest(
        project_name="p",
        system_prompt="s",
        providers=[Provider.openai],
        effort=Effort.medium,
    )
    checks: list[tuple[str, str, dict[str, Any] | None, int]] = [
        ("GET", "/health", None, 200),
        ("GET", "/providers", None, 200),
        ("POST", "/models/discover", {"providers": ["openai"]}, 200),
        ("GET", "/tools", None, 200),
        ("POST", "/plans", request.model_dump(mode="json"), 200),
        ("POST", "/plans/p1/replan", {"feedback": "cheaper"}, 200),
        ("PUT", "/plans/p1", plan_json, 200),
        ("GET", "/plans/p1", None, 200),
        ("GET", "/plans/p1/cost", None, 200),
        ("POST", "/plans/p1/generate", {"framework": "maf", "approved_tools": []}, 200),
        ("POST", "/plans/p1/publish", {"repo_name": "demo-1"}, 200),
        ("POST", "/plans/p1/evaluate", None, 200),
        ("POST", "/plans/p1/run", {"user_input": "hi"}, 200),
        ("POST", "/specs/generate", {"spec_text": "x", "filename": "s.yaml"}, 200),
        ("GET", "/plans/p1/spec", None, 200),
        ("GET", "/plans/p1/runs/abc/evaluation", None, 200),
        ("GET", "/plans/p1/runs/abc/otel", None, 200),
    ]
    for method, path, body, status in checks:
        response = api.request(method, path, json=body)
        assert response.status_code == status, (method, path, response.text)


def test_responses_have_the_expected_shapes(settings: Settings) -> None:
    api = client(settings)
    assert api.get("/health").json() == {"status": "ok"}
    assert api.get("/providers").json()[0]["missing_credentials"] == ["OPENAI_API_KEY"]
    assert (
        api.put("/plans/p1", json=PLAN.model_dump(mode="json")).json()[0]["code"]
        == "x.y"
    )
    assert api.get("/plans/p1/cost").json()["totals"] == {"USD": 0.5}
    assert api.get("/plans/p1/spec").text.startswith("spec_version")
    assert api.get("/plans/p1/spec").headers["content-type"].startswith("text/plain")
    assert api.get("/plans/p1/runs/abc/otel").json() == {"kind": "otel"}
    assert (
        api.post("/plans/p1/run", json={"user_input": "hi"}).json()["output"] == "hello"
    )


def test_plan_id_in_the_body_must_match_the_url(settings: Settings) -> None:
    response = client(settings).put("/plans/other", json=PLAN.model_dump(mode="json"))
    assert response.status_code == 400 and "must match" in response.json()["detail"]


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (PlanNotFoundError("no plan"), 404),
        (ConfigError("bad config"), 400),
        (UnsupportedProviderError("no provider"), 400),
        (PlanValidationError("invalid plan"), 422),
        (ProviderError("provider down"), 502),
        (PublishError("push failed"), 502),
    ],
)
def test_typed_errors_become_short_http_errors(
    settings: Settings, error: Exception, status: int
) -> None:
    def boom(s: Settings, plan_id: str) -> Plan:
        raise error

    response = client(settings, replace(fake_services(), get_plan=boom)).get(
        "/plans/p1"
    )
    assert response.status_code == status and response.json() == {"detail": str(error)}


def test_unexpected_errors_leak_nothing(settings: Settings) -> None:
    def boom(s: Settings, plan_id: str) -> Plan:
        raise RuntimeError("secret internals sk-should-not-appear /private/path")

    response = client(settings, replace(fake_services(), get_plan=boom)).get(
        "/plans/p1"
    )
    assert response.status_code == 500 and response.json() == {"detail": GENERIC_ERROR}
    assert "internals" not in response.text and "Traceback" not in response.text


def test_invalid_request_bodies_are_rejected_by_the_models(settings: Settings) -> None:
    api = client(settings)
    assert api.post("/plans", json={"project_name": "p"}).status_code == 422
    assert api.post("/plans/p1/generate", json={"framework": "nope"}).status_code == 422
    assert api.post("/models/discover", json={"providers": []}).status_code == 422


def test_openapi_builds_and_lists_exactly_the_documented_routes(
    settings: Settings,
) -> None:
    schema = client(settings).get("/openapi.json").json()
    found = {(m.upper(), p) for p, ops in schema["paths"].items() for m in ops}
    assert found == {
        ("GET", "/health"),
        ("GET", "/providers"),
        ("POST", "/models/discover"),
        ("GET", "/tools"),
        ("POST", "/plans"),
        ("POST", "/plans/{plan_id}/replan"),
        ("PUT", "/plans/{plan_id}"),
        ("GET", "/plans/{plan_id}"),
        ("GET", "/plans/{plan_id}/cost"),
        ("POST", "/plans/{plan_id}/generate"),
        ("POST", "/plans/{plan_id}/publish"),
        ("POST", "/plans/{plan_id}/evaluate"),
        ("POST", "/plans/{plan_id}/run"),
        ("POST", "/specs/generate"),
        ("GET", "/plans/{plan_id}/spec"),
        ("GET", "/plans/{plan_id}/runs/{run_id}/evaluation"),
        ("GET", "/plans/{plan_id}/runs/{run_id}/otel"),
    }
