"""OpenTelemetry setup for traces, metrics, and logs exported via OTLP."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from p2p_api.core.config import Settings

if TYPE_CHECKING:
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncEngine

_otel_initialized = False


def configure_telemetry(settings: Settings, service_name: str | None = None) -> None:
    """Initialize global OpenTelemetry providers and auto-instrumentation."""
    global _otel_initialized
    if _otel_initialized or not settings.otel_enabled:
        return

    resolved_service = service_name or settings.otel_service_name
    resource = Resource.create(
        {
            "service.name": resolved_service,
            "deployment.environment": settings.environment,
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint=settings.otel_exporter_otlp_endpoint,
                insecure=True,
            )
        )
    )
    trace.set_tracer_provider(tracer_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(
            endpoint=settings.otel_exporter_otlp_endpoint,
            insecure=True,
        ),
        export_interval_millis=15_000,
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(
                endpoint=settings.otel_exporter_otlp_endpoint,
                insecure=True,
            )
        )
    )
    set_logger_provider(logger_provider)

    otel_log_handler = LoggingHandler(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        logger_provider=logger_provider,
    )
    logging.getLogger().addHandler(otel_log_handler)

    HTTPXClientInstrumentor().instrument()
    RedisInstrumentor().instrument()
    _otel_initialized = True


def instrument_fastapi_and_db(app: FastAPI, engine: AsyncEngine) -> None:
    """Attach OpenTelemetry instrumentation to FastAPI and SQLAlchemy async engine."""
    FastAPIInstrumentor.instrument_app(app)
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)


def instrument_celery() -> None:
    """Attach OpenTelemetry instrumentation to Celery worker/beat processes."""
    CeleryInstrumentor().instrument()
