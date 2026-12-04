"""FastAPI application factory, exception handlers, and observability middleware."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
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
from starlette.exceptions import HTTPException as StarletteHTTPException

from p2p_api.api.health import router as health_router
from p2p_api.api.metrics import router as metrics_router
from p2p_api.api.openapi import custom_openapi
from p2p_api.api.schemas import ErrorDetail, ErrorEnvelope
from p2p_api.api.v1.admin import router as admin_router
from p2p_api.api.v1.auth import router as auth_router
from p2p_api.api.v1.orders import router as merchant_orders_router
from p2p_api.api.v1.rates import router as rates_router
from p2p_api.api.v1.trader import router as trader_router
from p2p_api.api.v1.user import (
    orders_router as v1_orders_router,
)
from p2p_api.api.v1.user import (
    router as user_orders_router,
)
from p2p_api.api.v1.wallet import router as wallet_router
from p2p_api.api.v1.webhooks import router as webhooks_router
from p2p_api.core.config import Settings, get_settings
from p2p_api.core.metrics import record_request_metrics
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_engine, get_session_factory
from p2p_api.services.admin import generate_startup_admin_credentials

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Manage startup telemetry, Bybit rate streamer, admin initialization, and graceful shutdown."""
    cfg: Settings = app.state.settings
    app.state.degraded_components = set()

    if cfg.otel_enabled:
        try:
            configure_telemetry(
                service_name=cfg.otel_service_name,
                environment=cfg.environment,
                otlp_endpoint=cfg.otel_exporter_otlp_endpoint,
                log_level=cfg.log_level,
                otel_enabled=cfg.otel_enabled,
            )
            instrument_fastapi_and_db(app, get_engine())
            logger.info("OpenTelemetry successfully initialized.")
        except Exception as exc:
            app.state.degraded_components.add("telemetry")
            logger.warning(
                "Failed to initialize OpenTelemetry; continuing in degraded mode without tracing: %s",
                exc,
            )

    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            admin_creds = await generate_startup_admin_credentials(session, cfg)
            app.state.admin_credentials = admin_creds
    except Exception as exc:
        app.state.degraded_components.add("database")
        logger.warning(
            "Could not generate admin credentials on startup; continuing in degraded mode: %s",
            exc,
        )

    bybit_streamer: BybitRateStreamer | None = None
    redis_client = get_redis_client()
    redis_available = True
    try:
        await redis_client.ping()
    except Exception as exc:
        redis_available = False
        app.state.degraded_components.add("redis")
        logger.warning(
            "Redis is unavailable on startup; continuing in degraded mode: %s",
            exc,
        )

    if cfg.bybit_ws_enabled:
        if not redis_available:
            app.state.degraded_components.add("bybit_ws")
            logger.warning(
                "Skipping Bybit WebSocket streamer due to Redis unavailability; falling back to REST/default rates."
            )
        else:
            try:
                streamer_config = BybitStreamerConfig(
                    ws_url=cfg.bybit_ws_url,
                    symbol=cfg.bybit_ws_symbol,
                    ping_interval_seconds=cfg.bybit_ws_ping_interval_seconds,
                    cache_ttl_seconds=cfg.bybit_ws_cache_ttl_seconds,
                )
                bybit_streamer = BybitRateStreamer(redis_client, streamer_config)
                bybit_streamer.start()
                app.state.bybit_streamer = bybit_streamer
                logger.info("Bybit WebSocket rate streamer started.")
            except Exception as exc:
                app.state.degraded_components.add("bybit_ws")
                logger.warning(
                    "Failed to start Bybit WebSocket streamer; degrading gracefully to REST/default rates: %s",
                    exc,
                )

    yield

    if bybit_streamer is not None:
        try:
            await bybit_streamer.stop()
        except Exception as exc:
            logger.warning("Error stopping Bybit streamer during shutdown: %s", exc)

    try:
        await redis_client.aclose()
    except Exception as exc:
        logger.warning("Error closing Redis client during shutdown: %s", exc)

    try:
        await get_engine().dispose()
    except Exception as exc:
        logger.warning("Error disposing database engine during shutdown: %s", exc)


def extract_client_ip(request: Request) -> str:
    """Extract client IP from reverse proxy headers with fallback to client socket."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if parts:
            return parts[0]
    real_ip = request.headers.get("X-Real-IP")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_allowed_origins,
        allow_credentials=cfg.cors_allow_credentials,
        allow_methods=cfg.cors_allow_methods,
        allow_headers=cfg.cors_allow_headers,
    )

    @app.middleware("http")
    async def security_headers_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Attach production-grade security headers to all responses."""
        response = await call_next(request)

        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none';"
        )

        if not cfg.debug and cfg.environment != "local":
            hsts_val = f"max-age={cfg.security_hsts_seconds}"
            if cfg.security_hsts_include_subdomains:
                hsts_val += "; includeSubDomains"
            if cfg.security_hsts_preload:
                hsts_val += "; preload"
            response.headers["Strict-Transport-Security"] = hsts_val
        return response

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Propagate trace context, client IP, and User-Agent, and attach X-Trace-Id header."""
        clear_log_context()
        incoming_trace_id = request.headers.get("X-Trace-Id") or str(uuid4())
        client_ip = extract_client_ip(request)
        user_agent = request.headers.get("User-Agent") or "unknown"

        request.state.trace_id = incoming_trace_id
        request.state.client_ip = client_ip
        request.state.user_agent = user_agent

        bind_log_context(
            trace_id=incoming_trace_id,
            client_ip=client_ip,
            user_agent=user_agent,
        )
        start_time = time.monotonic()
        try:
            response = await call_next(request)
            resolved_trace_id = get_current_trace_id() or incoming_trace_id
            response.headers["X-Trace-Id"] = resolved_trace_id
            record_request_metrics(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_seconds=time.monotonic() - start_time,
            )
            return response
        except Exception as exc:
            record_request_metrics(
                method=request.method,
                path=request.url.path,
                status_code=500,
                duration_seconds=time.monotonic() - start_time,
                error_code=getattr(exc, "code", "UNHANDLED_EXCEPTION"),
            )
            raise
        finally:
            clear_log_context()

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        """Render domain ApiError into standardized ErrorEnvelope JSON payload."""
        trace_id = get_current_trace_id() or getattr(_request.state, "trace_id", None)
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                trace_id=trace_id,
            )
        )
        response = JSONResponse(
            status_code=exc.status_code,
            content=envelope.model_dump(),
        )
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Render FastAPI RequestValidationError into standardized INVALID_PAYLOAD envelope."""
        trace_id = get_current_trace_id() or getattr(_request.state, "trace_id", None)
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="INVALID_PAYLOAD",
                message=str(exc.errors()),
                trace_id=trace_id,
            )
        )
        response = JSONResponse(
            status_code=400,
            content=envelope.model_dump(),
        )
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        """Render Starlette/FastAPI HTTPExceptions into standardized ErrorEnvelope."""
        trace_id = get_current_trace_id() or getattr(_request.state, "trace_id", None)
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code=code,
                message=str(exc.detail),
                trace_id=trace_id,
            )
        )
        response = JSONResponse(
            status_code=exc.status_code,
            content=envelope.model_dump(),
        )
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        """Catch-all exception handler providing graceful degradation and standardized error envelope."""
        logger.exception("Unhandled server exception: %s", exc)
        trace_id = get_current_trace_id() or getattr(_request.state, "trace_id", None)
        envelope = ErrorEnvelope(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal server error occurred",
                trace_id=trace_id,
            )
        )
        response = JSONResponse(
            status_code=500,
            content=envelope.model_dump(),
        )
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id
        return response

    app.include_router(health_router)
    app.include_router(metrics_router)
    app.include_router(rates_router)
    app.include_router(auth_router)
    app.include_router(v1_orders_router)
    app.include_router(user_orders_router)
    app.include_router(wallet_router)
    app.include_router(merchant_orders_router)
    app.include_router(trader_router)
    app.include_router(admin_router)
    app.include_router(webhooks_router)

    app.openapi = lambda: custom_openapi(app)

    return app


app = create_app()
