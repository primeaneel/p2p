"""Prometheus metrics registry and collectors for RED (Rate, Errors, Duration) and business KPIs."""

from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import TYPE_CHECKING

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import func, select

from p2p_api.db.models import Account, Dispute, Order, OrderStatus

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Dedicated registry for p2p platform metrics
REGISTRY = CollectorRegistry(auto_describe=True)

# -----------------------------------------------------------------------------
# 1. RED Metrics (Rate, Errors, Duration)
# -----------------------------------------------------------------------------

HTTP_REQUESTS_TOTAL = Counter(
    "p2p_http_requests_total",
    "Total count of HTTP requests processed by endpoint and status",
    ["method", "path", "status_code"],
    registry=REGISTRY,
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "p2p_http_request_duration_seconds",
    "HTTP request latency distribution in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)

HTTP_ERRORS_TOTAL = Counter(
    "p2p_http_errors_total",
    "Total count of HTTP error responses (4xx, 5xx)",
    ["method", "path", "error_code"],
    registry=REGISTRY,
)

# -----------------------------------------------------------------------------
# 2. Business KPIs & Financial Metrics
# -----------------------------------------------------------------------------

ORDERS_ACTIVE = Gauge(
    "p2p_orders_active",
    "Count of currently active orders grouped by state",
    ["status"],
    registry=REGISTRY,
)

ESCROW_USDT_TOTAL = Gauge(
    "p2p_escrow_usdt_total",
    "Total USDT held in escrow balances (user_frozen and trader_frozen)",
    ["account_type"],
    registry=REGISTRY,
)

DISPUTES_OPEN = Gauge(
    "p2p_disputes_open",
    "Count of open and unresolved arbitrated disputes",
    registry=REGISTRY,
)

CIRCUIT_BREAKER_ACTIVE = Gauge(
    "p2p_circuit_breaker_active",
    "Circuit breaker active status (1 = halted payouts, 0 = normal)",
    registry=REGISTRY,
)

BYBIT_LAST_TICKER_TIMESTAMP = Gauge(
    "p2p_rates_bybit_last_ticker_timestamp",
    "Unix epoch timestamp of last received Bybit USDTRUB spot ticker",
    registry=REGISTRY,
)

TRON_DEPOSIT_LISTENER_FAILURES = Counter(
    "p2p_tron_deposit_listener_failures_total",
    "Total number of unhandled exceptions encountered during Tron polling",
    registry=REGISTRY,
)

TRADER_SLA_DURATION_SECONDS = Histogram(
    "p2p_trader_sla_duration_seconds",
    "Time from trader order acceptance to payment receipt submission in seconds",
    buckets=(30, 60, 120, 300, 600, 900, 1800),
    registry=REGISTRY,
)


def record_request_metrics(
    method: str,
    path: str,
    status_code: int,
    duration_seconds: float,
    error_code: str | None = None,
) -> None:
    """Record RED metrics for an incoming HTTP request."""
    # Normalize path to prevent high-cardinality explosions
    clean_path = _normalize_metric_path(path)
    HTTP_REQUESTS_TOTAL.labels(
        method=method, path=clean_path, status_code=str(status_code)
    ).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(method=method, path=clean_path).observe(
        duration_seconds
    )
    if status_code >= 400:
        err = error_code or ("HTTP_5XX" if status_code >= 500 else "HTTP_4XX")
        HTTP_ERRORS_TOTAL.labels(method=method, path=clean_path, error_code=err).inc()


def record_bybit_ticker_received() -> None:
    """Record receipt of fresh Bybit ticker."""
    BYBIT_LAST_TICKER_TIMESTAMP.set(time.time())


def record_tron_listener_failure() -> None:
    """Increment Tron deposit listener failure counter."""
    TRON_DEPOSIT_LISTENER_FAILURES.inc()


def set_circuit_breaker_metric(active: bool) -> None:
    """Update circuit breaker gauge."""
    CIRCUIT_BREAKER_ACTIVE.set(1.0 if active else 0.0)


def record_trader_sla(duration_seconds: float) -> None:
    """Observe trader order fulfillment SLA duration."""
    TRADER_SLA_DURATION_SECONDS.observe(duration_seconds)


def _normalize_metric_path(path: str) -> str:
    """Collapse UUIDs and numeric IDs in endpoint path to avoid metric cardinality explosion."""
    parts = path.strip("/").split("/")
    clean_parts: list[str] = []
    for part in parts:
        if (len(part) == 36 and part.count("-") == 4) or part.isdigit():  # UUID or int
            clean_parts.append("{id}")
        else:
            clean_parts.append(part)
    return "/" + "/".join(clean_parts) if clean_parts else "/"


async def collect_live_business_metrics(
    session: AsyncSession,
    redis_client: Redis | None = None,
) -> None:
    """Gather current active orders, escrow totals, and open disputes for Prometheus scrape."""
    try:
        # Active orders by status
        active_statuses = (
            OrderStatus.CREATED.value,
            OrderStatus.PROCESSING.value,
            OrderStatus.AWAITING_RECEIPT.value,
            OrderStatus.ON_HOLD.value,
        )
        stmt_orders = (
            select(Order.status, func.count(Order.id))
            .where(Order.status.in_(active_statuses))
            .group_by(Order.status)
        )
        order_rows = (await session.execute(stmt_orders)).all()
        order_counts: dict[str, int] = {str(r[0]): int(r[1]) for r in order_rows}
        for st in active_statuses:
            ORDERS_ACTIVE.labels(status=st).set(float(order_counts.get(st, 0)))

        # Escrow frozen balances
        stmt_escrow = (
            select(
                Account.account_type,
                func.coalesce(func.sum(Account.balance_usdt), Decimal("0.000000")),
            )
            .where(Account.account_type.in_(("user_frozen", "trader_frozen")))
            .group_by(Account.account_type)
        )
        escrow_rows = (await session.execute(stmt_escrow)).all()
        escrow_sums: dict[str, float] = {str(r[0]): float(r[1]) for r in escrow_rows}
        ESCROW_USDT_TOTAL.labels(account_type="user_frozen").set(
            escrow_sums.get("user_frozen", 0.0)
        )
        ESCROW_USDT_TOTAL.labels(account_type="trader_frozen").set(
            escrow_sums.get("trader_frozen", 0.0)
        )

        # Open disputes
        stmt_disputes = select(func.count(Dispute.id)).where(Dispute.verdict.is_(None))
        open_count = (await session.execute(stmt_disputes)).scalar() or 0
        DISPUTES_OPEN.set(float(open_count))

        # Circuit breaker flag
        if redis_client is not None:
            cb_val = await redis_client.get("system:circuit_breaker:active")
            is_active = cb_val == "1" if isinstance(cb_val, str) else cb_val == b"1"
            CIRCUIT_BREAKER_ACTIVE.set(1.0 if is_active else 0.0)

    except Exception as exc:
        logger.warning("Failed to collect live business metrics: %s", exc)


def export_metrics_text() -> bytes:
    """Serialize all metrics in Prometheus text exposition format."""
    return generate_latest(REGISTRY)
