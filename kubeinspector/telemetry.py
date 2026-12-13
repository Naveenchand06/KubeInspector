"""Metrics, tracing and structured logging.

* **Metrics**: Prometheus counters/histograms, exposed at ``/metrics``. Metric
  objects are module-level (the Prometheus client idiom); labels are bounded
  (tool names come from the allowlist, outcomes are a fixed set) so cardinality
  can't be driven by user input.
* **Tracing**: ADK already emits OpenTelemetry spans for agent runs, LLM calls
  (with token usage) and tool calls. We only install a TracerProvider, add one
  root ``kubeinspector.investigation`` span, and optionally export via OTLP.
* **Logging**: one JSON object per line with ``request_id`` / ``investigation_id``
  from a ContextVar, so logs from concurrent requests can be told apart.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from prometheus_client import Counter, Histogram

# ------------------------------------------------------------------ metrics --
INVESTIGATIONS = Counter(
    "kubeinspector_investigations_total",
    "Investigations by outcome",
    ["outcome"],  # ok | error | budget_exceeded | timeout | rejected
)
INVESTIGATION_LATENCY = Histogram(
    "kubeinspector_investigation_duration_seconds",
    "Wall-clock duration of an investigation",
    buckets=(1, 2.5, 5, 10, 20, 30, 60, 90, 120, 180, 300),
)
TOOL_CALLS = Counter(
    "kubeinspector_tool_calls_total", "Tool calls by tool and outcome", ["tool", "outcome"]
)
TOOL_LATENCY = Histogram(
    "kubeinspector_tool_call_duration_seconds",
    "MCP tool call latency",
    ["tool"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20),
)
TOKENS = Counter("kubeinspector_llm_tokens_total", "LLM tokens consumed", ["kind"])
BUDGET_EXCEEDED = Counter("kubeinspector_budget_exceeded_total", "Budget limit hits", ["budget"])
REDACTIONS = Counter("kubeinspector_redactions_total", "Values redacted", ["kind"])
INJECTION_SUSPECTED = Counter(
    "kubeinspector_injection_suspected_total",
    "Tool outputs flagged as possible prompt injection",
)
RATE_LIMITED = Counter("kubeinspector_rate_limited_total", "Requests rejected by rate limiting")

# ------------------------------------------------------------------ logging --
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Minimal JSON-lines formatter (no extra dependency)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        rid = request_id_var.get()
        if rid:
            payload["request_id"] = rid
        for k, v in record.__dict__.items():
            if k not in _RESERVED and not k.startswith("_"):
                payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    handler = logging.StreamHandler(sys.stderr)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # The MCP SDK and httpx are chatty at INFO and may log request URLs.
    for noisy in ("httpx", "httpcore", "mcp", "google_genai"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, logging.getLevelName(level)))


# ------------------------------------------------------------------ tracing --
_tracing_configured = False


def disable_span_content_capture() -> None:
    """ADK records full prompts/responses in spans by default.

    That would copy cluster data (logs, specs) into whatever trace backend is
    configured, bypassing the LLM egress controls. Default it off; an operator
    can still opt in explicitly by setting the variable themselves.
    """
    os.environ.setdefault("ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS", "false")


def configure_tracing(service_name: str) -> bool:
    """Install an SDK TracerProvider with an OTLP exporter if available.

    The exporter reads the standard ``OTEL_EXPORTER_OTLP_*`` env vars. Returns
    False (and leaves tracing as a no-op) when the optional ``otlp`` extra is
    not installed, so tracing never becomes a hard dependency.
    """
    global _tracing_configured
    if _tracing_configured:
        return True
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logging.getLogger(__name__).warning(
            "OTEL_ENABLED=true but the 'otlp' extra is not installed; tracing disabled"
        )
        return False
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _tracing_configured = True
    return True


def tracer() -> Any:
    from opentelemetry import trace

    return trace.get_tracer("kubeinspector")
