"""OpenTelemetry capture. Strands emits spans natively; this module collects and tags them.

Strands has no switch for message content, so with OTEL_CAPTURE_CONTENT=false the content
events and attributes are removed from every collected span. Case tagging uses Strands'
own `trace_attributes` (set when an agent is built, see `agents.build_agent`).
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_project.redaction import redact
from agent_project.reports import OtelDump
from agent_project.settings import Settings, secret_values
from agent_project.spec_model import Framework

logger = logging.getLogger(__name__)

CASE_ATTRIBUTE = "eval.case"
_current_case: ContextVar[str | None] = ContextVar("current_case", default=None)

# A name or attribute key carries message content when it contains one of these words,
# unless it is about token usage.
_CONTENT_WORDS = (
    "message",
    "choice",
    "instruction",
    "arguments",
    "result",
    "prompt",
    "completion",
    "content",
)
_USAGE_WORDS = ("usage", "token")


def current_case() -> str | None:
    return _current_case.get()


def _is_content(name: str) -> bool:
    return not any(w in name for w in _USAGE_WORDS) and any(w in name for w in _CONTENT_WORDS)


def strip_content(span: dict[str, Any]) -> dict[str, Any]:
    """Remove prompt, completion and tool payload text from a span dictionary."""
    attributes = span.get("attributes") or {}
    span["attributes"] = {k: v for k, v in attributes.items() if not _is_content(k)}
    span["events"] = [e for e in span.get("events") or [] if not _is_content(str(e.get("name")))]
    return span


class SpanCapture:
    """The in-memory exporter plus the spans collected per case."""

    def __init__(
        self, exporter: InMemorySpanExporter, secrets: list[str], capture_content: bool
    ) -> None:
        self.exporter = exporter
        self.secrets = secrets
        self.capture_content = capture_content
        self.spans: list[dict[str, Any]] = []

    @contextmanager
    def case(self, name: str) -> Iterator[None]:
        """Agents built inside the block tag their spans with `name`; spans are then collected."""
        self.exporter.clear()
        token = _current_case.set(name)
        try:
            yield
        finally:
            _current_case.reset(token)
            self.collect()

    def collect(self) -> None:
        for span in self.exporter.get_finished_spans():
            self.spans.append(_span_dict(span, self.secrets, self.capture_content))
        self.exporter.clear()


def _span_dict(span: ReadableSpan, secrets: list[str], capture_content: bool) -> dict[str, Any]:
    """JSON-serializable span with every configured secret removed."""
    text = redact(span.to_json(), [json.dumps(s)[1:-1] for s in secrets] + secrets)
    data: dict[str, Any] = json.loads(text)
    return data if capture_content else strip_content(data)


_capture: SpanCapture | None = None


def capture_spans(settings: Settings) -> SpanCapture:
    """Install the exporter ONCE, before any agent exists. Later calls return the same capture."""
    global _capture
    if _capture is None:
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _capture = SpanCapture(exporter, secret_values(settings), settings.otel_capture_content)
        logger.debug("span capture installed")
    return _capture


def dump_spans(capture: SpanCapture, path: Path, framework: Framework, run_id: str) -> Path:
    """Write the OtelDump JSON (validated by its model first)."""
    dump = OtelDump(framework=framework, run_id=run_id, spans=capture.spans)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump.model_dump_json(indent=2), encoding="utf-8")
    return path
