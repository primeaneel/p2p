"""Structured JSON logging with trace/entity context propagation and secret scrubbing."""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

trace_id_var: ContextVar[str | None] = ContextVar("trace_id", default=None)
order_id_var: ContextVar[str | None] = ContextVar("order_id", default=None)
merchant_id_var: ContextVar[str | None] = ContextVar("merchant_id", default=None)
trader_id_var: ContextVar[str | None] = ContextVar("trader_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
role_var: ContextVar[str | None] = ContextVar("role", default=None)
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)
user_agent_var: ContextVar[str | None] = ContextVar("user_agent", default=None)

SENSITIVE_KEYS = frozenset(
    {
        "x-api-key",
        "x-signature",
        "api_key",
        "api_secret",
        "secret",
        "totp_secret",
        "private_key",
        "password",
        "authorization",
        "card_number",
        "card",
        "pan",
        "cvv",
        "token",
    }
)


def sanitize_payload(data: Any) -> Any:
    """Recursively redact sensitive keys before logging or persisting audit payloads."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for key, value in data.items():
            key_lower = str(key).lower()
            if key_lower in SENSITIVE_KEYS or any(
                marker in key_lower
                for marker in ("secret", "password", "private_key", "card", "token")
            ):
                sanitized[str(key)] = "[REDACTED]"
            else:
                sanitized[str(key)] = sanitize_payload(value)
        return sanitized
    if isinstance(data, list):
        return [sanitize_payload(item) for item in data]
    return data


def bind_log_context(
    *,
    trace_id: str | None = None,
    order_id: str | None = None,
    merchant_id: str | None = None,
    trader_id: str | None = None,
    user_id: str | None = None,
    role: str | None = None,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Bind request/task identifiers to ContextVars for structured logging."""
    if trace_id is not None:
        trace_id_var.set(trace_id)
    if order_id is not None:
        order_id_var.set(order_id)
    if merchant_id is not None:
        merchant_id_var.set(merchant_id)
    if trader_id is not None:
        trader_id_var.set(trader_id)
    if user_id is not None:
        user_id_var.set(user_id)
    if role is not None:
        role_var.set(role)
    if client_ip is not None:
        client_ip_var.set(client_ip)
    if user_agent is not None:
        user_agent_var.set(user_agent)


def clear_log_context() -> None:
    """Reset entity ContextVars after request or task completion."""
    trace_id_var.set(None)
    order_id_var.set(None)
    merchant_id_var.set(None)
    trader_id_var.set(None)
    user_id_var.set(None)
    role_var.set(None)
    client_ip_var.set(None)
    user_agent_var.set(None)


def get_current_client_ip() -> str | None:
    """Return active client IP address from ContextVar."""
    return client_ip_var.get()


def get_current_user_agent() -> str | None:
    """Return active HTTP User-Agent string from ContextVar."""
    return user_agent_var.get()


def get_current_trace_id() -> str | None:
    """Return active OpenTelemetry trace_id hex string or ContextVar fallback."""
    span = trace.get_current_span()
    span_ctx = span.get_span_context()
    if span_ctx.is_valid:
        return format(span_ctx.trace_id, "032x")
    return trace_id_var.get()


class JsonLogFormatter(logging.Formatter):
    """Emit structured JSON log records compatible with OTEL and ELK ingestion."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        """Format log record into structured JSON payload with OpenTelemetry context."""
        span = trace.get_current_span()
        span_ctx = span.get_span_context()
        otel_trace_id = format(span_ctx.trace_id, "032x") if span_ctx.is_valid else None
        otel_span_id = format(span_ctx.span_id, "016x") if span_ctx.is_valid else None

        payload: dict[str, Any] = {
            "@timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": self._service_name,
            "message": record.getMessage(),
            "trace_id": otel_trace_id or trace_id_var.get(),
            "span_id": otel_span_id,
            "client_ip": getattr(record, "client_ip", None) or client_ip_var.get(),
            "user_agent": getattr(record, "user_agent", None) or user_agent_var.get(),
            "order_id": getattr(record, "order_id", None) or order_id_var.get(),
            "user_id": getattr(record, "user_id", None) or user_id_var.get(),
            "role": getattr(record, "role", None) or role_var.get(),
            "merchant_id": getattr(record, "merchant_id", None)
            or merchant_id_var.get(),
            "trader_id": getattr(record, "trader_id", None) or trader_id_var.get(),
        }

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload["context"] = sanitize_payload(extra_fields)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", service_name: str = "p2p-api") -> None:
    """Configure root logger to emit single-line structured JSON to stdout."""
    root = logging.getLogger()
    root.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter(service_name=service_name))

    root.handlers.clear()
    root.addHandler(handler)
