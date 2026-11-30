"""Prometheus metrics exposition endpoint (/metrics)."""

from __future__ import annotations

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST

from p2p_api.api.deps import DbSessionDep, RedisDep
from p2p_api.core.metrics import collect_live_business_metrics, export_metrics_text

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_class=Response)
async def get_prometheus_metrics(
    session: DbSessionDep,
    redis_client: RedisDep,
) -> Response:
    """Expose application RED and business KPI metrics in Prometheus text exposition format."""
    await collect_live_business_metrics(session, redis_client=redis_client)
    return Response(
        content=export_metrics_text(),
        media_type=CONTENT_TYPE_LATEST,
    )
