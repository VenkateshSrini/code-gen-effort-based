"""Generate a project from a plan or from an uploaded spec (no LLM at any point)."""

from collections.abc import Collection
from pathlib import Path

from adaptive_planner.commands import Runner, run_isolated
from adaptive_planner.contract import SPEC_VERSION
from adaptive_planner.errors import ConfigError, PlanValidationError
from adaptive_planner.files import load_tool_registry
from adaptive_planner.generator import generate_files
from adaptive_planner.manifest import read_manifest
from adaptive_planner.planner import format_issues
from adaptive_planner.project_env import project_environment
from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.results import GenerationResult
from adaptive_planner.schemas import Framework, ProjectSpec, Provider
from adaptive_planner.services.context import load_context
from adaptive_planner.services.state import StoredPlan, load_plan, save_plan
from adaptive_planner.settings import Settings
from adaptive_planner.spec import JSON_SUFFIX, build_spec, parse_spec
from adaptive_planner.validation import has_errors, validate


def template_directory(settings: Settings, framework: Framework) -> Path:
    return settings.templates_dir / framework.value


async def _generate(
    settings: Settings,
    spec: ProjectSpec,
    adapters: dict[Provider, Adapter],
    run: Runner,
) -> GenerationResult:
    """The one generation path: manifest, validation with the plan validator, files, checks."""
    template_dir = template_directory(settings, spec.framework)
    manifest = read_manifest(template_dir)
    if manifest.spec_version != SPEC_VERSION:
        raise ConfigError(
            f"The {spec.framework.value} template supports spec_version {manifest.spec_version}, "
            f"but this app writes {SPEC_VERSION}. Rebuild and verify the template."
        )
    providers = list(dict.fromkeys(a.model.provider for a in spec.agents))
    pctx = await load_context(
        settings,
        providers,
        adapters,
        supported_providers=frozenset(manifest.supported_providers),
    )
    issues = validate(spec, pctx.validation)
    if has_errors(issues):
        raise PlanValidationError("The spec is not valid:\n" + format_issues(issues))
    env = project_environment(settings, providers)
    return generate_files(settings, spec, template_dir, env, run)


async def generate_project(
    settings: Settings,
    plan_id: str,
    framework: Framework,
    approved_tools: Collection[str],
    adapters: dict[Provider, Adapter] = ADAPTERS,
    run: Runner = run_isolated,
) -> GenerationResult:
    stored = load_plan(settings, plan_id)
    plan = stored.plan.model_copy(update={"framework": framework})
    registry = load_tool_registry(settings.tools_registry_path)
    result = await _generate(
        settings, build_spec(plan, registry, approved_tools), adapters, run
    )
    save_plan(settings, StoredPlan(request=stored.request, plan=plan))
    return result


async def generate_from_spec(
    settings: Settings,
    spec_text: str,
    filename: str,
    adapters: dict[Provider, Adapter] = ADAPTERS,
    run: Runner = run_isolated,
) -> GenerationResult:
    """A user-edited or uploaded spec: same loader, same validator, same generation."""
    spec = parse_spec(spec_text, filename, filename.lower().endswith(JSON_SUFFIX))
    return await _generate(settings, spec, adapters, run)
