"""Unit tests for structured JSON logging and secret scrubbing."""

from __future__ import annotations

import json
import logging

from p2p_observability.logging import (
    JsonLogFormatter,
    bind_log_context,
    clear_log_context,
)


def test_json_log_formatter_scrubs_secrets_and_includes_context() -> None:
    clear_log_context()
    bind_log_context(
        trace_id="trace-123",
        order_id="ord-123",
        merchant_id="mer-123",
        trader_id="trd-123",
    )
    formatter = JsonLogFormatter(service_name="p2p-api")
    record = logging.LogRecord(
        name="p2p_observability.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Order processed",
        args=(),
        exc_info=None,
    )
    record.extra_fields = {
        "api_secret": "do-not-leak",
        "x-signature": "abcdef",
        "status": "paid",
    }
    parsed = json.loads(formatter.format(record))
    clear_log_context()

    assert parsed["trace_id"] == "trace-123"
    assert parsed["order_id"] == "ord-123"
    assert parsed["merchant_id"] == "mer-123"
    assert parsed["trader_id"] == "trd-123"
    assert parsed["context"]["api_secret"] == "[REDACTED]"
    assert parsed["context"]["x-signature"] == "[REDACTED]"
    assert parsed["context"]["status"] == "paid"
