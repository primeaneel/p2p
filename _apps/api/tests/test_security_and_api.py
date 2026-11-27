"""Unit and API contract tests for Merchant Gateway, HMAC-SHA256, logging, and webhooks."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import Request
from fastapi.testclient import TestClient
from p2p_api.api.deps import AuthenticatedRequest, authenticate_merchant, get_redis
from p2p_api.core.config import Settings
from p2p_api.core.logging import JsonLogFormatter, bind_log_context, clear_log_context
from p2p_api.core.security import compute_hmac_sha256, verify_hmac_signature
from p2p_api.db.models import Merchant, Order, OrderStatus
from p2p_api.db.session import get_db_session
from p2p_api.main import create_app
from p2p_api.tasks.webhooks import WEBHOOK_RETRY_DELAYS_SECONDS


def _make_test_merchant() -> Merchant:
    return Merchant(
        id=uuid4(),
        name="Test Merchant",
        api_key="pk_live_test123",
        api_secret="sk_live_supersecret",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )


def test_hmac_signature_verification() -> None:
    raw = b'{"merchant_order_id":"m-1","amount_rub":"5000.00"}'
    sig = compute_hmac_sha256("secret-key", raw)
    assert verify_hmac_signature("secret-key", raw, sig) is True
    assert verify_hmac_signature("secret-key", raw, "0" * 64) is False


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
        name="p2p_api.test",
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


def test_webhook_retry_schedule_matches_contract() -> None:
    assert WEBHOOK_RETRY_DELAYS_SECONDS == (5, 30, 120, 600, 3600)


def test_health_live_endpoint() -> None:
    app = create_app(Settings(otel_enabled=False))
    with TestClient(app) as client:
        resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "checks": {"api": "up"}}


def test_hmac_auth_runs_before_body_deserialization() -> None:
    app = create_app(Settings(otel_enabled=False))
    merchant = _make_test_merchant()

    mock_session = MagicMock()
    execute_result = MagicMock()
    execute_result.scalar_one_or_none.return_value = merchant
    mock_session.execute = AsyncMock(return_value=execute_result)

    async def _override_session():
        yield mock_session

    app.dependency_overrides[get_db_session] = _override_session

    with TestClient(app) as client:
        resp = client.post(
            "/v1/orders/create",
            content=b"{malformed-json",
            headers={
                "X-Api-Key": merchant.api_key,
                "X-Signature": "deadbeef",
                "Content-Type": "application/json",
            },
        )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"


def test_create_order_rejects_float_amount_and_checks_maintenance_mode() -> None:
    app = create_app(Settings(otel_enabled=False))
    merchant = _make_test_merchant()

    mock_redis = MagicMock()
    mock_redis.get = AsyncMock(return_value="0")
    mock_session = MagicMock()

    async def _override_session():
        yield mock_session

    async def _override_redis():
        return mock_redis

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_redis] = _override_redis

    async def _override_auth(request: Request) -> AuthenticatedRequest:
        return AuthenticatedRequest(merchant=merchant, raw_body=await request.body())

    app.dependency_overrides[authenticate_merchant] = _override_auth

    with TestClient(app) as client:
        float_resp = client.post(
            "/v1/orders/create",
            json={
                "merchant_order_id": "m-1",
                "amount_rub": 5000.0,
                "qr_payload": "https://qr.nspk.ru/AD10001?sum=500000",
                "webhook_url": "https://merchant.example.com/wh",
            },
        )
        assert float_resp.status_code == 400
        assert float_resp.json()["error"]["code"] == "INVALID_PAYLOAD"

        mock_redis.get = AsyncMock(return_value="1")
        maint_resp = client.post(
            "/v1/orders/create",
            json={
                "merchant_order_id": "m-1",
                "amount_rub": "5000.00",
                "qr_payload": "https://qr.nspk.ru/AD10001?sum=500000",
                "webhook_url": "https://merchant.example.com/wh",
            },
        )
        assert maint_resp.status_code == 503
        assert maint_resp.json()["error"]["code"] == "MAINTENANCE_MODE"


def test_create_order_idempotent_replay_and_get_order(monkeypatch: Any) -> None:
    app = create_app(Settings(otel_enabled=False))
    merchant = _make_test_merchant()
    now = datetime.now(UTC)

    existing_order = Order(
        id=uuid4(),
        merchant_id=merchant.id,
        merchant_order_id="m-ord-100",
        status=OrderStatus.CREATED.value,
        amount_rub=Decimal("5000.00"),
        rate_locked=Decimal("92.500000"),
        amount_usdt=Decimal("54.054054"),
        platform_fee_usdt=Decimal("1.081081"),
        trader_spread_usdt=Decimal("0.000000"),
        qr_payload="https://qr.nspk.ru/AD10001?sum=500000",
        qr_hash="a" * 64,
        webhook_url="https://merchant.example.com/wh",
        expires_at=now + timedelta(minutes=10),
        created_at=now,
        updated_at=now,
    )

    mock_redis = MagicMock()
    mock_redis.get = AsyncMock(return_value="0")

    async def _override_redis():
        return mock_redis

    async def _override_session():
        yield MagicMock()

    async def _override_auth(request: Request) -> AuthenticatedRequest:
        return AuthenticatedRequest(merchant=merchant, raw_body=await request.body())

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_redis] = _override_redis
    app.dependency_overrides[authenticate_merchant] = _override_auth

    monkeypatch.setattr(
        "p2p_api.api.v1.orders.create_order",
        AsyncMock(return_value=(existing_order, False)),
    )
    monkeypatch.setattr(
        "p2p_api.api.v1.orders.get_merchant_order",
        AsyncMock(return_value=(existing_order, None)),
    )

    with TestClient(app) as client:
        replay_resp = client.post(
            "/v1/orders/create",
            json={
                "merchant_order_id": "m-ord-100",
                "amount_rub": "5000.00",
                "qr_payload": "https://qr.nspk.ru/AD10001?sum=500000",
                "webhook_url": "https://merchant.example.com/wh",
            },
        )
        assert replay_resp.status_code == 200
        body = replay_resp.json()
        assert body["amount_rub"] == "5000.00"
        assert body["amount_usdt"] == "54.054054"
        assert body["rate_locked"] == "92.500000"

        get_resp = client.get(f"/v1/orders/{existing_order.id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["receipt_url"] is None
