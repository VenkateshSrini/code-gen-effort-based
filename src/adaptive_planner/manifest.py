"""The template manifest: written only by a passing `verify-template --write-manifest`."""

from pathlib import Path

import yaml
from pydantic import StrictInt, StrictStr, ValidationError

from adaptive_planner.contract import MANIFEST_FILENAME
from adaptive_planner.errors import ConfigError
from adaptive_planner.files import format_errors
from adaptive_planner.schemas import Framework, Provider, Strict


class TemplateManifest(Strict):
    framework: Framework
    spec_version: StrictInt
    supported_providers: list[Provider]
    verified_at: StrictStr


def manifest_path(template_dir: Path) -> Path:
    return template_dir / MANIFEST_FILENAME


def read_manifest(template_dir: Path) -> TemplateManifest:
    """The app refuses to use a template that has no valid manifest."""
    path = manifest_path(template_dir)
    if not path.exists():
        raise ConfigError(
            f"{template_dir} has no {MANIFEST_FILENAME}. Verify the template with "
            "'verify-template --framework <name> --write-manifest' first."
        )
    try:
        return TemplateManifest.model_validate(
            yaml.safe_load(path.read_text(encoding="utf-8"))
        )
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"{path}: cannot read manifest ({error}).") from None
    except ValidationError as error:
        raise ConfigError(format_errors(error, path)) from None


def write_manifest(template_dir: Path, manifest: TemplateManifest) -> None:
    data = manifest.model_dump(mode="json")
    manifest_path(template_dir).write_text(
        yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
    )
