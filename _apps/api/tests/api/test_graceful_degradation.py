"""Unit tests for system-wide graceful degradation behaviors."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from p2p_api.core.config import Settings
from p2p_api.main import create_app, lifespan
from pytest_mock import MockerFixture


def test_global_exception_handler_returns_standard_error_envelope() -> None:
    """Unhandled server errors return 500 with standardized ErrorEnvelope without leaking stack traces."""
    app = create_app(Settings(otel_enabled=False))

    test_router = APIRouter()

    @test_router.get("/test-internal-error")
    async def crash_endpoint() -> None:
        raise RuntimeError("Simulated catastrophic crash")

    app.include_router(test_router)

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/test-internal-error")
        assert resp.status_code == 500
        data = resp.json()
        assert "error" in data
        assert data["error"]["code"] == "INTERNAL_SERVER_ERROR"
        assert "Simulated catastrophic crash" not in data["error"]["message"]
        assert resp.headers.get("X-Trace-Id") is not None


def test_http_exception_handler_returns_standard_error_envelope() -> None:
    """Standard HTTP errors (e.g. 404) return standardized ErrorEnvelope."""
    app = create_app(Settings(otel_enabled=False))

    with TestClient(app) as client:
        resp = client.get("/v1/non-existent-route-for-testing")
        assert resp.status_code == 404
        data = resp.json()
        assert "error" in data
        assert data["error"]["code"] == "NOT_FOUND"
        assert resp.headers.get("X-Trace-Id") is not None


@pytest.mark.anyio
async def test_lifespan_degrades_when_otel_fails(mocker: MockerFixture) -> None:
    """Lifespan does not crash when OpenTelemetry initialization fails."""
    mocker.patch(
        "p2p_api.main.configure_telemetry",
        side_effect=RuntimeError("OTel exporter connection failed"),
    )
    mocker.patch("p2p_api.main.get_engine")
    mocker.patch("p2p_api.main.get_session_factory")
    mocker.patch("p2p_api.main.get_redis_client")

    app = create_app(Settings(otel_enabled=True, bybit_ws_enabled=False))

    async with lifespan(app):
        assert "telemetry" in app.state.degraded_components


@pytest.mark.anyio
async def test_lifespan_degrades_when_database_fails(mocker: MockerFixture) -> None:
    """Lifespan does not crash when database connection for admin credentials fails."""
    mocker.patch(
        "p2p_api.main.generate_startup_admin_credentials",
        side_effect=RuntimeError("DB connection refused"),
    )
    mocker.patch("p2p_api.main.get_engine")
    mocker.patch("p2p_api.main.get_redis_client")

    app = create_app(Settings(otel_enabled=False, bybit_ws_enabled=False))

    async with lifespan(app):
        assert "database" in app.state.degraded_components


@pytest.mark.anyio
async def test_lifespan_degrades_when_redis_fails(mocker: MockerFixture) -> None:
    """Lifespan does not crash when Redis is unavailable, skipping Bybit WS safely."""
    mock_redis = MagicMock()
    mock_redis.ping = AsyncMock(side_effect=ConnectionError("Redis down"))
    mock_redis.aclose = AsyncMock()
    mocker.patch("p2p_api.main.get_redis_client", return_value=mock_redis)
    mocker.patch("p2p_api.main.get_engine")
    mocker.patch("p2p_api.main.get_session_factory")

    app = create_app(Settings(otel_enabled=False, bybit_ws_enabled=True))

    async with lifespan(app):
        assert "redis" in app.state.degraded_components
        assert "bybit_ws" in app.state.degraded_components


@pytest.mark.anyio
async def test_lifespan_shutdown_isolated_error_handling(mocker: MockerFixture) -> None:
    """Errors during streamer stop do not abort Redis or DB cleanup during shutdown."""
    mock_redis = MagicMock()
    mock_redis.ping = AsyncMock(return_value=True)
    mock_redis.aclose = AsyncMock()
    mocker.patch("p2p_api.main.get_redis_client", return_value=mock_redis)

    mock_engine = MagicMock()
    mock_engine.dispose = AsyncMock()
    mocker.patch("p2p_api.main.get_engine", return_value=mock_engine)
    mocker.patch("p2p_api.main.get_session_factory")

    mock_streamer = MagicMock()
    mock_streamer.start = MagicMock()
    mock_streamer.stop = AsyncMock(side_effect=RuntimeError("Stop failed"))
    mocker.patch("p2p_api.main.BybitRateStreamer", return_value=mock_streamer)

    app = create_app(Settings(otel_enabled=False, bybit_ws_enabled=True))

    async with lifespan(app):
        pass

    assert mock_streamer.stop.await_count == 1
    assert mock_redis.aclose.await_count == 1
    assert mock_engine.dispose.await_count == 1


def test_health_ready_graceful_degradation(mocker: MockerFixture) -> None:
    """Readiness endpoint returns 503 when critical systems are down, and 200 degraded when only optional systems are down."""
    from p2p_api.api.deps import get_db_session, get_redis

    app = create_app(Settings(otel_enabled=False))

    mock_session = MagicMock()
    mock_session.execute = AsyncMock(return_value=None)
    mock_redis = MagicMock()
    mock_redis.ping = AsyncMock(return_value=True)

    app.dependency_overrides[get_db_session] = lambda: mock_session
    app.dependency_overrides[get_redis] = lambda: mock_redis

    with TestClient(app) as client:
        app.state.degraded_components = set()
        resp = client.get("/health/ready")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

        app.state.degraded_components = {"telemetry"}
        resp = client.get("/health/ready")
        assert resp.status_code == 200
        assert resp.json()["status"] == "degraded"
        assert resp.json()["checks"]["telemetry"] == "degraded"

        mock_session.execute = AsyncMock(side_effect=RuntimeError("DB disconnected"))
        resp = client.get("/health/ready")
        assert resp.status_code == 503
        assert resp.json()["status"] == "degraded"
        assert resp.json()["checks"]["postgres"] == "down"
