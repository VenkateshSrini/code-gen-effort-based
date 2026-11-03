"""Entry point: build Settings once, compose the app, mount the UI, run uvicorn."""

import sys
from collections.abc import Sequence

import gradio as gr
import uvicorn
from fastapi import FastAPI

from adaptive_planner.api import create_app
from adaptive_planner.errors import ConfigError
from adaptive_planner.logging_setup import configure_logging
from adaptive_planner.providers import validate_credentials
from adaptive_planner.service_set import Services
from adaptive_planner.settings import Settings, load_settings
from adaptive_planner.ui import build_ui


def build_app(settings: Settings, services: Services | None = None) -> FastAPI:
    """One FastAPI app: the API routes, with the Gradio UI mounted at UI_MOUNT_PATH."""
    app = create_app(settings, services)
    mounted = gr.mount_gradio_app(
        app, build_ui(settings, services), path=settings.ui_mount_path
    )
    app_type: FastAPI = mounted
    return app_type


def prepare(settings: Settings) -> None:
    """Startup checks that need no network: folders, and credentials of the providers in use."""
    for folder in (settings.state_dir, settings.output_dir):
        folder.mkdir(parents=True, exist_ok=True)
    validate_credentials(
        settings, [settings.planner_provider, *settings.default_providers]
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Exit with ONE clear message listing every configuration problem, never a stack trace."""
    try:
        settings = load_settings()
        prepare(settings)
    except ConfigError as error:
        sys.stderr.write(
            f"The application cannot start. Fix these and try again:\n{error}\n"
        )
        return 2
    configure_logging(settings)
    uvicorn.run(
        build_app(settings),
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
