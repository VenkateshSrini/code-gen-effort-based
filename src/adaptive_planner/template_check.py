"""`verify-template` (section 16.3.5): the gate every template must pass.

Runs every check and reports all failures at once. A manifest is written only when
every check passed.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from adaptive_planner.commands import Runner, run_command
from adaptive_planner.contract import SPEC_VERSION
from adaptive_planner.errors import ConfigError
from adaptive_planner.files import load_policy
from adaptive_planner.manifest import TemplateManifest, write_manifest
from adaptive_planner.results import TemplateReport
from adaptive_planner.schemas import Framework, Provider
from adaptive_planner.settings import Settings, load_settings
from adaptive_planner.template_runtime import RUNTIME_CHECKS, read_supported_providers
from adaptive_planner.template_spec_content import check_spec_content
from adaptive_planner.template_static import (
    CheckEnv,
    check_dependencies,
    check_files,
    check_gitignore,
    check_literals,
    check_package_managers,
    check_secrets,
    check_sizes,
    find_package,
)

STATIC_CHECKS = (
    check_files,
    check_dependencies,
    check_package_managers,
    check_sizes,
    check_literals,
    check_spec_content,
    check_gitignore,
    check_secrets,
)


def _report(
    framework: Framework, failures: list[str], providers: list[Provider]
) -> TemplateReport:
    return TemplateReport(
        framework=framework,
        passed=not failures,
        failures=failures,
        supported_providers=providers,
        manifest_written=False,
    )


def _make_env(
    settings: Settings, framework: Framework, template_dir: Path, package: str
) -> CheckEnv:
    return CheckEnv(
        template_dir=template_dir,
        package=package,
        framework=framework,
        policy=load_policy(settings.policy_path),
        max_file_lines=settings.template_max_file_lines,
        max_function_lines=settings.template_max_function_lines,
        duplicate_min_lines=settings.template_duplicate_min_lines,
        timeout=settings.command_timeout_seconds,
        contract_root=settings.contract_tests_dir.resolve(),
    )


def verify_template(
    settings: Settings,
    framework: Framework,
    write_manifest_file: bool = False,
    run: Runner = run_command,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> TemplateReport:
    """Verify `TEMPLATES_DIR/<framework>`. Never raises for a bad template; reports instead."""
    # absolute: the checks run commands from inside the template folder
    template_dir = (settings.templates_dir / framework.value).resolve()
    if not (template_dir / "src").is_dir():
        return _report(
            framework,
            [f"[files] {template_dir} is not a template (no src/ directory)"],
            [],
        )
    package = find_package(template_dir)
    if package is None:
        return _report(
            framework, ["[files] expected exactly one package directory under src/"], []
        )
    env = _make_env(settings, framework, template_dir, package)
    failures = [f for check in STATIC_CHECKS for f in check(env)]
    failures += [f for check in RUNTIME_CHECKS for f in check(env, run)]
    provider_failures, providers = read_supported_providers(env, run)
    failures += provider_failures
    report = _report(framework, failures, providers)
    if report.passed and write_manifest_file:
        manifest = TemplateManifest(
            framework=framework,
            spec_version=SPEC_VERSION,
            supported_providers=providers,
            verified_at=now().isoformat(),
        )
        write_manifest(template_dir, manifest)
        return report.model_copy(update={"manifest_written": True})
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verify-template", description=__doc__)
    parser.add_argument(
        "--framework", required=True, choices=[f.value for f in Framework]
    )
    parser.add_argument("--write-manifest", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = verify_template(
            load_settings(), Framework(args.framework), args.write_manifest
        )
    except ConfigError as error:
        sys.stderr.write(f"Configuration problem:\n{error}\n")
        return 2
    for failure in report.failures:
        sys.stdout.write(f"FAIL {failure}\n")
    status = "PASSED" if report.passed else f"FAILED ({len(report.failures)} problems)"
    sys.stdout.write(f"verify-template {report.framework.value}: {status}\n")
    if report.manifest_written:
        sys.stdout.write("manifest written\n")
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
