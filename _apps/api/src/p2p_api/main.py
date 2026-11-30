"""FastAPI application factory, exception handlers, and observability middleware."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from p2p_domain.exceptions import ApiError
from p2p_observability.logging import (
    bind_log_context,
    clear_log_context,
    configure_logging,
    get_current_trace_id,
)
from p2p_observability.telemetry import configure_telemetry, instrument_fastapi_and_db
from p2p_rates import BybitRateStreamer, BybitStreamerConfig

from p2p_api.api.health import router as health_router
from p2p_api.api.schemas import ErrorDetail, ErrorEnvelope
from p2p_api.api.v1.admin import router as admin_router
from p2p_api.api.v1.auth import router as auth_router
from p2p_api.api.v1.orders import router as merchant_orders_router
from p2p_api.api.v1.trader import router as trader_router
from p2p_api.api.v1.user import (
    orders_router as v1_orders_router,
)
from p2p_api.api.v1.user import (
    router as user_orders_router,
)
from p2p_api.api.v1.wallet import router as wallet_router
from p2p_api.core.config import Settings, get_settings
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_engine, get_session_factory
from p2p_api.services.admin import generate_startup_admin_credentials

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Manage startup telemetry, Bybit rate streamer, admin initialization, and graceful shutdown."""
    cfg: Settings = app.state.settings
    if cfg.otel_enabled:
        configure_telemetry(
            service_name=cfg.otel_service_name,
            environment=cfg.environment,
            otlp_endpoint=cfg.otel_exporter_otlp_endpoint,
            log_level=cfg.log_level,
            otel_enabled=cfg.otel_enabled,
        )
        instrument_fastapi_and_db(app, get_engine())

    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            admin_creds = await generate_startup_admin_credentials(session, cfg)
            app.state.admin_credentials = admin_creds
    except Exception as exc:
        logger.warning("Could not generate admin credentials on startup: %s", exc)

    bybit_streamer: BybitRateStreamer | None = None
    redis_client = get_redis_client()
    if cfg.bybit_ws_enabled:
        streamer_config = BybitStreamerConfig(
            ws_url=cfg.bybit_ws_url,
            symbol=cfg.bybit_ws_symbol,
            ping_interval_seconds=cfg.bybit_ws_ping_interval_seconds,
            cache_ttl_seconds=cfg.bybit_ws_cache_ttl_seconds,
        )
        bybit_streamer = BybitRateStreamer(redis_client, streamer_config)
        bybit_streamer.start()

    yield

    if bybit_streamer is not None:
        await bybit_streamer.stop()

    await redis_client.aclose()
    await get_engine().dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI ASGI application."""
    cfg = settings or get_settings()
    configure_logging(level=cfg.log_level, service_name=cfg.otel_service_name)

    app = FastAPI(
        title="P2P Processing Platform API",
        version="0.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        default_response_class=JSONResponse,
        lifespan=lifespan,
    )
    app.state.settings = cfg

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Propagate trace context and attach X-Trace-Id header to HTTP responses."""
        clear_log_context()
        incoming_trace_id = request.headers.get("X-Trace-Id") or str(uuid4())
        bind_log_context(trace_id=incoming_trace_id)
        try:
            response = await call_next(request)
            resolved_trace_id = get_current_trace_id() or incoming_trace_id
            response.headers["X-Trace-Id"] = resolved_trace_id
            return response
        finally:
            clear_log_context()

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        """Render domain ApiError into standardized ErrorEnvelope JSON payload."""
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                trace_id=get_current_trace_id(),
            )
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=envelope.model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Render FastAPI RequestValidationError into standardized INVALID_PAYLOAD envelope."""
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="INVALID_PAYLOAD",
                message=str(exc.errors()),
                trace_id=get_current_trace_id(),
            )
        )
        return JSONResponse(
            status_code=400,
            content=envelope.model_dump(),
        )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(v1_orders_router)
    app.include_router(user_orders_router)
    app.include_router(wallet_router)
    app.include_router(merchant_orders_router)
    app.include_router(trader_router)
    app.include_router(admin_router)

    from p2p_api.codegen import custom_openapi

    app.openapi = lambda: custom_openapi(app)

    return app


app = create_app()
