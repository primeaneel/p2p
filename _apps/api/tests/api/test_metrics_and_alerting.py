"""Tests for Prometheus metrics collection, /metrics endpoint, and Ops alerting service."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
from conftest import TestEnv
from fastapi.testclient import TestClient
from p2p_api.core.config import Settings
from p2p_api.core.metrics import (
    CIRCUIT_BREAKER_ACTIVE,
    record_bybit_ticker_received,
    record_request_metrics,
    record_trader_sla,
    record_tron_listener_failure,
    set_circuit_breaker_metric,
)
from p2p_api.main import create_app
from p2p_api.services.alerting import OpsAlertService


def test_metrics_endpoint_exposition(test_env: TestEnv) -> None:
    """GET /metrics returns 200 with Prometheus exposition format including RED and business series."""
    resp = test_env.client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("Content-Type", "")
    content = resp.text
    assert "p2p_http_requests_total" in content
    assert "p2p_http_request_duration_seconds" in content
    assert "p2p_orders_active" in content
    assert "p2p_escrow_usdt_total" in content
    assert "p2p_circuit_breaker_active" in content
    assert "p2p_disputes_open" in content


def test_red_metrics_recorded_by_middleware() -> None:
    """HTTP requests through app automatically record rate, status, and latency."""
    app = create_app(Settings(otel_enabled=False))
    with TestClient(app) as client:
        # 1. Normal request
        r1 = client.get("/health/live")
        assert r1.status_code == 200

        # 2. Not found request
        r2 = client.get("/non-existent-endpoint-404")
        assert r2.status_code == 404

        # 3. Check metrics export
        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        text = metrics_resp.text
        assert (
            'p2p_http_requests_total{method="GET",path="/health/live",status_code="200"}'
            in text
        )
        assert (
            'p2p_http_requests_total{method="GET",path="/non-existent-endpoint-404",status_code="404"}'
            in text
        )


def test_metric_helper_functions() -> None:
    """Helper recording functions update Prometheus counters and gauges properly."""
    record_request_metrics("POST", "/v1/orders/create", 200, 0.05)
    record_request_metrics(
        "POST", "/v1/orders/create", 500, 0.12, error_code="INTERNAL_ERROR"
    )
    record_bybit_ticker_received()
    record_tron_listener_failure()
    record_trader_sla(145.0)
    set_circuit_breaker_metric(True)
    assert CIRCUIT_BREAKER_ACTIVE._value.get() == 1.0

    set_circuit_breaker_metric(False)
    assert CIRCUIT_BREAKER_ACTIVE._value.get() == 0.0


@pytest.mark.anyio
async def test_ops_alert_service_telegram_success() -> None:
    """OpsAlertService sends formatted markdown message to Telegram Ops chat."""
    mock_resp = httpx.Response(
        200,
        json={"ok": True},
        request=httpx.Request("POST", "https://api.telegram.org/bot12345/sendMessage"),
    )
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(return_value=mock_resp)

    service = OpsAlertService(
        Settings(
            telegram_bot_token="12345:TEST_TOKEN",
            telegram_ops_chat_id="-100987654321",
        ),
        http_client=mock_client,
    )
    sent = await service.send_ops_alert(
        title="Bybit WebSocket Stalled",
        message="No ticker updates received for 35 seconds",
        severity="critical",
        context={"last_price": "92.50", "stalled_seconds": 35},
    )
    assert sent is True
    mock_client.post.assert_called_once()
    call_args = mock_client.post.call_args
    assert call_args[1]["json"]["chat_id"] == "-100987654321"
    assert "Bybit WebSocket Stalled" in call_args[1]["json"]["text"]


@pytest.mark.anyio
async def test_ops_alert_service_graceful_on_http_failure() -> None:
    """Network failure during alert delivery does not raise an exception."""
    mock_client = AsyncMock(spec=httpx.AsyncClient)
    mock_client.post = AsyncMock(side_effect=httpx.ConnectError("Network is down"))

    service = OpsAlertService(
        Settings(
            telegram_ops_chat_id="-100987654321",
        ),
        http_client=mock_client,
    )
    sent = await service.send_ops_alert(
        title="Test Alert",
        message="This is a test message",
        severity="warning",
    )
    assert sent is False
