"""Logging: readable lines for local work, one JSON object per line for staging and prod."""

import json
import logging
from datetime import UTC, datetime

from adaptive_planner.settings import Settings

JSON_STAGES = ("staging", "prod")
READABLE = "%(asctime)s %(levelname)s %(name)s: %(message)s"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            entry["exception"] = record.exc_info[
                0
            ].__name__  # the type only, never the text
        return json.dumps(entry)


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        JsonFormatter()
        if settings.app_env in JSON_STAGES
        else logging.Formatter(READABLE)
    )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(settings.log_level)
