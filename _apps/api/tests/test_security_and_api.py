"""Unit and API contract tests for Merchant Gateway, HMAC-SHA256, logging, and webhooks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import fakeredis
import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from p2p_api.api.deps import AuthenticatedRequest, authenticate_merchant, get_redis
from p2p_api.core.config import Settings
from p2p_api.db.models import Merchant, Order, OrderStatus
from p2p_api.db.redis import MAINTENANCE_MODE_KEY
from p2p_api.db.session import get_db_session
from p2p_api.main import create_app
from p2p_api.services.rate_provider import RATE_CACHE_KEY, RateProvider
from p2p_api.tasks.webhooks import WEBHOOK_RETRY_DELAYS_SECONDS
from pytest_mock import MockerFixture


def _make_test_merchant() -> Merchant:
    return Merchant(
        id=uuid4(),
        name="Test Merchant",
        api_key="pk_live_test123",
        api_secret="sk_live_supersecret",
        fee_rate=Decimal("0.020000"),
        is_active=True,
    )


def test_webhook_retry_schedule_matches_contract() -> None:
    assert WEBHOOK_RETRY_DELAYS_SECONDS == (5, 30, 120, 600, 3600)


def test_health_live_endpoint() -> None:
    app = create_app(Settings(otel_enabled=False))
    with TestClient(app) as client:
        resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "checks": {"api": "up"}}


def test_hmac_auth_runs_before_body_deserialization(mocker: MockerFixture) -> None:
    app = create_app(Settings(otel_enabled=False))
    merchant = _make_test_merchant()

    mock_session = mocker.MagicMock()
    execute_result = mocker.MagicMock()
    execute_result.scalar_one_or_none.return_value = merchant
    mock_session.execute = mocker.AsyncMock(return_value=execute_result)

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


def test_create_order_rejects_float_amount_and_checks_maintenance_mode(
    mocker: MockerFixture,
) -> None:
    app = create_app(Settings(otel_enabled=False))
    merchant = _make_test_merchant()

    fake_server = fakeredis.FakeServer()
    fake_redis = fakeredis.FakeAsyncRedis(server=fake_server, decode_responses=True)
    mock_session = mocker.MagicMock()

    async def _override_session():
        yield mock_session

    async def _override_redis():
        return fake_redis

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

        fake_redis_sync = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
        fake_redis_sync.set(MAINTENANCE_MODE_KEY, "1")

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


def test_create_order_idempotent_replay_and_get_order(
    mocker: MockerFixture,
) -> None:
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

    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)

    async def _override_redis():
        return fake_redis

    async def _override_session():
        yield mocker.MagicMock()

    async def _override_auth(request: Request) -> AuthenticatedRequest:
        return AuthenticatedRequest(merchant=merchant, raw_body=await request.body())

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[get_redis] = _override_redis
    app.dependency_overrides[authenticate_merchant] = _override_auth

    mocker.patch(
        "p2p_api.api.v1.orders.create_order",
        new=mocker.AsyncMock(return_value=(existing_order, False)),
    )
    mocker.patch(
        "p2p_api.api.v1.orders.get_merchant_order",
        new=mocker.AsyncMock(return_value=(existing_order, None)),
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


@pytest.mark.anyio
async def test_rate_provider_caches_in_fakeredis_and_falls_back(
    mocker: MockerFixture,
) -> None:
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    settings = Settings(
        rate_provider_url="http://mock-services:8090/v1/rate/usdt-rub",
        default_exchange_rate=Decimal("90.000000"),
    )
    provider = RateProvider(settings=settings, redis_client=fake_redis)

    mock_response = mocker.MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"rate": "91.750000"}
    http_get = mocker.patch(
        "httpx.AsyncClient.get",
        new=mocker.AsyncMock(return_value=mock_response),
    )

    # First call hits external provider and caches in FakeAsyncRedis
    rate1 = await provider.get_usdt_rub_rate()
    assert rate1 == Decimal("91.750000")
    assert await fake_redis.get(RATE_CACHE_KEY) == "91.750000"
    assert http_get.await_count == 1

    # Second call reads from FakeAsyncRedis without HTTP call
    rate2 = await provider.get_usdt_rub_rate()
    assert rate2 == Decimal("91.750000")
    assert http_get.await_count == 1

    # On cache miss + provider outage, falls back to default_exchange_rate
    await fake_redis.delete(RATE_CACHE_KEY)
    http_get.side_effect = httpx.ConnectError("mock down")
    rate3 = await provider.get_usdt_rub_rate()
    assert rate3 == Decimal("90.000000")
