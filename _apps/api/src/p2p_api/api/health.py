"""Healthcheck endpoints for container orchestration and readiness probes."""

from __future__ import annotations

from fastapi import APIRouter, Response, status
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
    response: Response,
    session: DbSessionDep,
    redis_client: RedisDep,
) -> HealthResponse:
    """Verify PostgreSQL and Redis connectivity."""
    checks: dict[str, str] = {}
    healthy = True

    try:
        await session.execute(text("SELECT 1"))
        checks["postgres"] = "up"
    except Exception:
        checks["postgres"] = "down"
        healthy = False

    try:
        await redis_client.ping()  # type: ignore[misc]
        checks["redis"] = "up"
    except Exception:
        checks["redis"] = "down"
        healthy = False

    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="degraded", checks=checks)

    return HealthResponse(status="ok", checks=checks)
