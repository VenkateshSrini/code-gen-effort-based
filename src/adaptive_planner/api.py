"""The HTTP API: thin routes, each calling one service function (section 9.2)."""

import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from adaptive_planner.errors import (
    ConfigError,
    PlanNotFoundError,
    PlanValidationError,
    ProviderError,
    PublishError,
    UnsupportedProviderError,
)
from adaptive_planner.results import (
    CostReport,
    DiscoverRequest,
    DiscoveryResult,
    EvalRunResult,
    GenerateRequest,
    GenerationResult,
    ProviderStatus,
    PublishRequest,
    PublishResult,
    ReplanRequest,
    RunRequest,
    RunResult,
    SpecUpload,
)
from adaptive_planner.schemas import Plan, PlanRequest, ToolSpec, ValidationIssue
from adaptive_planner.service_set import Services, default_services
from adaptive_planner.settings import Settings

logger = logging.getLogger(__name__)

# typed error -> HTTP status. Messages are short and safe (no stack traces, no secrets).
STATUS: dict[type[Exception], int] = {
    PlanNotFoundError: 404,
    ConfigError: 400,
    UnsupportedProviderError: 400,
    PlanValidationError: 422,
    ProviderError: 502,
    PublishError: 502,
}
GENERIC_ERROR = "Something went wrong on the server. Check the server log."
JSON_MEDIA = "application/json"


def _problem(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": message})


def register_errors(app: FastAPI) -> None:
    def typed(status: int) -> Callable[[Request, Exception], Awaitable[Response]]:
        async def handle(request: Request, error: Exception) -> Response:
            return _problem(status, str(error))

        return handle

    for error_type, status in STATUS.items():
        app.add_exception_handler(error_type, typed(status))

    async def unexpected(request: Request, error: Exception) -> Response:
        logger.exception("unhandled error on %s", request.url.path)
        return _problem(500, GENERIC_ERROR)

    app.add_exception_handler(Exception, unexpected)


def catalog_routes(app: FastAPI, settings: Settings, svc: Services) -> None:
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/providers")
    def providers() -> list[ProviderStatus]:
        return svc.get_provider_status(settings)

    @app.post("/models/discover")
    async def discover(body: DiscoverRequest) -> DiscoveryResult:
        return await svc.discover_models(settings, body.providers, body.models_only)

    @app.get("/tools")
    def tools() -> list[ToolSpec]:
        return svc.list_tools(settings)


def plan_routes(app: FastAPI, settings: Settings, svc: Services) -> None:
    @app.post("/plans")
    async def create(body: PlanRequest) -> Plan:
        return await svc.create_plan(settings, body)

    @app.post("/plans/{plan_id}/replan")
    async def replan(plan_id: str, body: ReplanRequest) -> Plan:
        return await svc.replan(settings, plan_id, body.feedback)

    @app.put("/plans/{plan_id}")
    async def update(plan_id: str, body: Plan) -> list[ValidationIssue]:
        if body.plan_id != plan_id:
            raise ConfigError(
                f"The plan id in the body ('{body.plan_id}') must match the URL."
            )
        return await svc.update_plan(settings, body)

    @app.get("/plans/{plan_id}")
    def read(plan_id: str) -> Plan:
        return svc.get_plan(settings, plan_id)

    @app.get("/plans/{plan_id}/cost")
    async def cost(plan_id: str) -> CostReport:
        return await svc.plan_cost(settings, plan_id)


def project_routes(app: FastAPI, settings: Settings, svc: Services) -> None:
    @app.post("/plans/{plan_id}/generate")
    async def generate(plan_id: str, body: GenerateRequest) -> GenerationResult:
        return await svc.generate_project(
            settings, plan_id, body.framework, body.approved_tools
        )

    @app.post("/specs/generate")
    async def from_spec(body: SpecUpload) -> GenerationResult:
        return await svc.generate_from_spec(settings, body.spec_text, body.filename)

    @app.post("/plans/{plan_id}/publish")
    async def publish(plan_id: str, body: PublishRequest) -> PublishResult:
        return await svc.publish_project(settings, plan_id, body.repo_name)

    @app.post("/plans/{plan_id}/run")
    async def run(plan_id: str, body: RunRequest) -> RunResult:
        return await svc.run_project(settings, plan_id, body.user_input)

    @app.post("/plans/{plan_id}/evaluate")
    async def evaluate(plan_id: str) -> EvalRunResult:
        return await svc.run_evaluation(settings, plan_id)


def file_routes(app: FastAPI, settings: Settings, svc: Services) -> None:
    @app.get("/plans/{plan_id}/spec", response_class=PlainTextResponse)
    def spec(plan_id: str) -> str:
        return svc.read_spec_text(settings, plan_id)

    @app.get("/plans/{plan_id}/runs/{run_id}/evaluation")
    def evaluation_file(plan_id: str, run_id: str) -> Response:
        text = svc.read_run_file(settings, plan_id, run_id, "evaluation")
        return Response(content=text, media_type=JSON_MEDIA)

    @app.get("/plans/{plan_id}/runs/{run_id}/otel")
    def otel_file(plan_id: str, run_id: str) -> Response:
        text = svc.read_run_file(settings, plan_id, run_id, "otel")
        return Response(content=text, media_type=JSON_MEDIA)


def create_app(settings: Settings, services: Services | None = None) -> FastAPI:
    svc = services or default_services()
    app = FastAPI(title="Adaptive Multi-Agent Planner")
    register_errors(app)
    for register in (catalog_routes, plan_routes, project_routes, file_routes):
        register(app, settings, svc)
    return app
