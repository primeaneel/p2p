"""Healthcheck endpoints for container orchestration and readiness probes."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import text

from p2p_api.api.deps import DbSessionDep, RedisDep
from p2p_api.api.schemas import HealthResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=HealthResponse)
async def liveness() -> HealthResponse:
    """Lightweight liveness probe."""
    return HealthResponse(status="ok", checks={"api": "up"})


@router.get("/ready", response_model=HealthResponse)
async def readiness(
    request: Request,
    response: Response,
    session: DbSessionDep,
    redis_client: RedisDep,
) -> HealthResponse:
    """Verify PostgreSQL, Redis, and subsystem readiness with graceful degradation reporting."""
    checks: dict[str, str] = {}
    critical_healthy = True

    try:
        await session.execute(text("SELECT 1"))
        checks["postgres"] = "up"
    except Exception:
        checks["postgres"] = "down"
        critical_healthy = False

    try:
        await redis_client.ping()
        checks["redis"] = "up"
    except Exception:
        checks["redis"] = "down"
        critical_healthy = False

    bybit_streamer = getattr(request.app.state, "bybit_streamer", None)
    if bybit_streamer is not None:
        checks["bybit_ws"] = "up" if bybit_streamer.is_running else "degraded"

    degraded_components: set[str] = getattr(
        request.app.state, "degraded_components", set()
    )
    for comp in degraded_components:
        if comp not in checks:
            checks[comp] = "degraded"

    if not critical_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="degraded", checks=checks)

    overall_status = (
        "degraded"
        if (degraded_components or any(v == "degraded" for v in checks.values()))
        else "ok"
    )
    return HealthResponse(status=overall_status, checks=checks)
