"""Celery application instance and beat schedule."""

from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init
from p2p_observability.logging import configure_logging
from p2p_observability.telemetry import configure_telemetry, instrument_celery

from p2p_api.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "p2p_api",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["p2p_api.tasks.webhooks", "p2p_api.tasks.timers"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "process-order-timers-every-15s": {
            "task": "p2p_api.tasks.timers.process_order_timers",
            "schedule": 15.0,
        }
    },
)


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
