"""Celery application instance and beat schedule."""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from collections.abc import Coroutine
from typing import Any

from celery import Celery
from celery.signals import task_failure, worker_process_init
from p2p_observability.logging import configure_logging
from p2p_observability.telemetry import configure_telemetry, instrument_celery

from p2p_api.core.config import get_settings


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run an async coroutine synchronously, safely handling running event loops."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def check_celery_broker_health(app: Celery | None = None) -> bool:
    """Verify that the Celery broker connection can be acquired."""
    active_app = app or celery_app
    try:
        with active_app.connection_for_read() as conn:
            conn.ensure_connection(max_retries=1)
            return True
    except Exception:
        return False


settings = get_settings()

celery_app = Celery(
    "p2p_api",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "p2p_api.tasks.webhooks",
        "p2p_api.tasks.timers",
        "p2p_api.tasks.maintenance",
        "p2p_api.tasks.notifications",
        "p2p_api.tasks.blockchain",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="default",
    task_routes={
        "p2p_api.tasks.webhooks.*": {"queue": "webhooks"},
        "p2p_api.tasks.notifications.*": {"queue": "notifications"},
        "p2p_api.tasks.timers.*": {"queue": "timers"},
        "p2p_api.tasks.maintenance.*": {"queue": "maintenance"},
        "p2p_api.tasks.blockchain.*": {"queue": "blockchain"},
    },
    beat_schedule={
        "poll-trc20-deposits-every-15s": {
            "task": "p2p_api.tasks.blockchain.poll_trc20_deposits_task",
            "schedule": 15.0,
        },
        "sweep-trc20-deposits-every-5m": {
            "task": "p2p_api.tasks.blockchain.sweep_trc20_deposits_task",
            "schedule": 300.0,
        },
        "process-trc20-withdrawals-every-30s": {
            "task": "p2p_api.tasks.blockchain.process_trc20_withdrawals_task",
            "schedule": 30.0,
        },
        "process-order-timers-every-15s": {
            "task": "p2p_api.tasks.timers.process_order_timers",
            "schedule": 15.0,
        },
        "refresh-exchange-rate-cache-every-30s": {
            "task": "p2p_api.tasks.maintenance.refresh_rate_cache_task",
            "schedule": 30.0,
        },
        "run-platform-maintenance-every-minute": {
            "task": "p2p_api.tasks.maintenance.run_maintenance_task",
            "schedule": 60.0,
        },
        "snapshot-platform-metrics-every-5m": {
            "task": "p2p_api.tasks.maintenance.snapshot_platform_metrics_task",
            "schedule": 300.0,
        },
        "audit-ledger-invariants-every-5m": {
            "task": "p2p_api.tasks.maintenance.audit_ledger_invariants_task",
            "schedule": 300.0,
        },
    },
)

logger = logging.getLogger(__name__)


@worker_process_init.connect
def _init_worker_observability(**_kwargs: object) -> None:
    """Initialize structured JSON logging and OpenTelemetry in Celery worker processes."""
    worker_settings = get_settings()
    configure_logging(
        level=worker_settings.log_level,
        service_name="p2p-celery-worker",
    )
    configure_telemetry(
        service_name="p2p-celery-worker",
        environment=worker_settings.environment,
        otlp_endpoint=worker_settings.otel_exporter_otlp_endpoint,
        log_level=worker_settings.log_level,
        otel_enabled=worker_settings.otel_enabled,
    )
    instrument_celery()


@task_failure.connect
def _on_task_failure(
    task_id: str,
    exception: Exception,
    sender: Any,
    **_kwargs: object,
) -> None:
    """Log structured error when a Celery background task fails."""
    logger.error(
        "Celery background task execution failed",
        extra={
            "extra_fields": {
                "task_name": getattr(sender, "name", str(sender)),
                "task_id": task_id,
                "error": str(exception),
            }
        },
    )
