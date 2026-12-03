"""Telemetry service: OpenTelemetry spans kept in a bounded in-process buffer, plus platform counters.

Spans are queryable through the operations API. The buffer is filtered by tenant before it is
returned, so one tenant's operator cannot read another tenant's span attributes.
"""

from __future__ import annotations

import threading
from collections import Counter, deque
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

TENANT_ATTR = "platform.tenant_id"


class BufferExporter(SpanExporter):
    def __init__(self, size: int) -> None:
        self.spans: deque[ReadableSpan] = deque(maxlen=size)
        self._lock = threading.Lock()

    def export(self, spans):  # type: ignore[override]
        with self._lock:
            self.spans.extend(spans)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None


class Telemetry:
    def __init__(self, buffer_size: int) -> None:
        self.exporter = BufferExporter(buffer_size)
        self.provider = TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer = self.provider.get_tracer("p47-platform")
        self.counters: Counter[str] = Counter()
        self._lock = threading.Lock()

    def count(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self.counters[name] += amount

    def metrics(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self.counters.items()))

    def recent_spans(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for span in reversed(list(self.exporter.spans)):
            attrs = dict(span.attributes or {})
            if attrs.get(TENANT_ATTR) != tenant_id:
                continue
            duration = ((span.end_time or 0) - (span.start_time or 0)) / 1_000_000
            rows.append({
                "name": span.name,
                "trace_id": format(span.context.trace_id, "032x"),
                "span_id": format(span.context.span_id, "016x"),
                "duration_ms": round(duration, 3),
                "attributes": {k: v for k, v in attrs.items() if k != TENANT_ATTR},
            })
            if len(rows) >= limit:
                break
        return rows

    def shutdown(self) -> None:
        self.provider.shutdown()
