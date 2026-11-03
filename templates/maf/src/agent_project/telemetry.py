"""OpenTelemetry capture. MAF emits spans natively; this module only collects and tags them."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from agent_framework.observability import configure_otel_providers
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_project.redaction import redact
from agent_project.reports import OtelDump
from agent_project.settings import Settings, secret_values
from agent_project.spec_model import Framework

logger = logging.getLogger(__name__)

CASE_ATTRIBUTE = "eval.case"
_current_case: ContextVar[str | None] = ContextVar("current_case", default=None)


class _CaseTagger(SpanProcessor):
    """Tags every span started during a case with the case name (a span attribute)."""

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        case = _current_case.get()
        if case is not None:
            span.set_attribute(CASE_ATTRIBUTE, case)


class SpanCapture:
    """The in-memory exporter plus the spans collected per case."""

    def __init__(self, exporter: InMemorySpanExporter, secrets: list[str]) -> None:
        self.exporter = exporter
        self.secrets = secrets
        self.spans: list[dict[str, Any]] = []

    @contextmanager
    def case(self, name: str) -> Iterator[None]:
        """Spans created inside the block are tagged with `name` and then collected."""
        self.exporter.clear()
        token = _current_case.set(name)
        try:
            yield
        finally:
            _current_case.reset(token)
            provider = trace.get_tracer_provider()
            if isinstance(provider, TracerProvider):
                provider.force_flush()
            self.collect()

    def collect(self) -> None:
        for span in self.exporter.get_finished_spans():
            self.spans.append(_span_dict(span, self.secrets))
        self.exporter.clear()


def _span_dict(span: ReadableSpan, secrets: list[str]) -> dict[str, Any]:
    """JSON-serializable span with every configured secret removed."""
    text = redact(span.to_json(), [json.dumps(s)[1:-1] for s in secrets] + secrets)
    data: dict[str, Any] = json.loads(text)
    return data


_capture: SpanCapture | None = None


def capture_spans(settings: Settings) -> SpanCapture:
    """Install the exporter ONCE, before any agent runs. Later calls return the same capture."""
    global _capture
    if _capture is None:
        exporter = InMemorySpanExporter()
        configure_otel_providers(
            exporters=[exporter], enable_sensitive_data=settings.otel_capture_content
        )
        provider = trace.get_tracer_provider()
        if isinstance(provider, TracerProvider):
            provider.add_span_processor(_CaseTagger())
        _capture = SpanCapture(exporter, secret_values(settings))
        logger.debug("span capture installed")
    return _capture


def dump_spans(capture: SpanCapture, path: Path, framework: Framework, run_id: str) -> Path:
    """Write the OtelDump JSON (validated by its model first)."""
    dump = OtelDump(framework=framework, run_id=run_id, spans=capture.spans)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump.model_dump_json(indent=2), encoding="utf-8")
    return path
