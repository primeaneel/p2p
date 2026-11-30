"""Asynchronous merchant webhook delivery with exponential backoff (5s, 30s, 2m, 10m, 1h)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
from p2p_domain.security import compute_hmac_sha256
from p2p_observability.logging import bind_log_context, clear_log_context
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import Order, WebhookDelivery
from p2p_api.db.session import get_session_factory
from p2p_api.tasks.celery_app import celery_app, run_async

logger = logging.getLogger(__name__)

WEBHOOK_RETRY_DELAYS_SECONDS: tuple[int, ...] = (5, 30, 120, 600, 3600)


def build_webhook_payload(
    *,
    event_id: str,
    order_id: str,
    merchant_order_id: str,
    status: str,
    amount_rub: str,
    amount_usdt: str,
    rate_locked: str,
    receipt_url: str | None = None,
    occurred_at: str | None = None,
) -> dict[str, Any]:
    """Build canonical webhook event payload matching docs/API_CONTRACTS.md."""
    return {
        "event_id": event_id,
        "event_type": "order.status_changed",
        "order_id": order_id,
        "merchant_order_id": merchant_order_id,
        "status": status,
        "amount_rub": amount_rub,
        "amount_usdt": amount_usdt,
        "rate_locked": rate_locked,
        "receipt_url": receipt_url,
        "occurred_at": occurred_at or datetime.now(UTC).isoformat(),
    }


async def record_webhook_delivery_async(
    session: AsyncSession,
    *,
    order_id: UUID,
    event_id: str,
    event_type: str,
    status: str,
    webhook_url: str,
    response_status_code: int | None,
    attempt: int,
    is_success: bool,
    error_message: str | None = None,
) -> WebhookDelivery:
    """Directly persist webhook delivery attempt with existing DB session."""
    delivery = WebhookDelivery(
        order_id=order_id,
        event_id=event_id,
        event_type=event_type,
        status=status,
        webhook_url=webhook_url,
        response_status_code=response_status_code,
        attempt=attempt,
        is_success=is_success,
        error_message=error_message,
    )
    session.add(delivery)
    await session.commit()
    return delivery


def record_webhook_delivery(
    *,
    order_id: str,
    event_id: str,
    event_type: str,
    status: str,
    webhook_url: str,
    response_status_code: int | None,
    attempt: int,
    is_success: bool,
    error_message: str | None = None,
) -> None:
    """Persist webhook delivery attempt in DB for split-screen dispute review ([MVP] §7.1)."""

    async def _insert() -> None:
        """Insert webhook delivery record into the database."""
        try:
            parsed_order_id = UUID(order_id)
        except Exception:
            return
        async with get_session_factory()() as session:
            await record_webhook_delivery_async(
                session,
                order_id=parsed_order_id,
                event_id=event_id,
                event_type=event_type,
                status=status,
                webhook_url=webhook_url,
                response_status_code=response_status_code,
                attempt=attempt,
                is_success=is_success,
                error_message=error_message,
            )

    try:
        run_async(_insert())
    except Exception as exc:
        logger.warning("Could not persist webhook delivery to DB: %s", exc)


@celery_app.task(
    bind=True,
    name="p2p_api.tasks.webhooks.deliver_order_webhook",
    max_retries=len(WEBHOOK_RETRY_DELAYS_SECONDS),
)
def deliver_order_webhook(
    self: Any,
    *,
    webhook_url: str,
    merchant_id: str,
    merchant_secret: str,
    payload: dict[str, Any],
) -> None:
    """Deliver signed HMAC-SHA256 webhook POST request with exponential backoff."""
    settings = get_settings()
    order_id = str(payload.get("order_id", ""))
    event_id = str(payload.get("event_id", ""))
    event_type = str(payload.get("event_type", "order.status_changed"))
    order_status = str(payload.get("status", ""))
    attempt = int(getattr(self.request, "retries", 0)) + 1
    bind_log_context(order_id=order_id, merchant_id=merchant_id)

    raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    signature = compute_hmac_sha256(secret=merchant_secret, raw_body=raw_body)

    response_status: int | None = None
    try:
        with httpx.Client(timeout=settings.webhook_timeout_seconds) as client:
            response = client.post(
                webhook_url,
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Signature": signature,
                },
            )
        response_status = response.status_code
        if 200 <= response.status_code < 300:
            record_webhook_delivery(
                order_id=order_id,
                event_id=event_id,
                event_type=event_type,
                status=order_status,
                webhook_url=webhook_url,
                response_status_code=response.status_code,
                attempt=attempt,
                is_success=True,
            )
            logger.info(
                "Webhook delivered",
                extra={
                    "extra_fields": {
                        "event_id": payload.get("event_id"),
                        "status_code": response.status_code,
                    }
                },
            )
            return
        raise RuntimeError(f"Webhook endpoint returned HTTP {response.status_code}")
    except Exception as exc:
        record_webhook_delivery(
            order_id=order_id,
            event_id=event_id,
            event_type=event_type,
            status=order_status,
            webhook_url=webhook_url,
            response_status_code=response_status,
            attempt=attempt,
            is_success=False,
            error_message=str(exc),
        )
        retry_idx = attempt - 1
        if retry_idx >= len(WEBHOOK_RETRY_DELAYS_SECONDS):
            logger.error(
                "Webhook delivery exhausted retries",
                extra={
                    "extra_fields": {
                        "event_id": payload.get("event_id"),
                        "error": str(exc),
                    }
                },
            )
            return
        countdown = WEBHOOK_RETRY_DELAYS_SECONDS[retry_idx]
        logger.warning(
            "Webhook delivery failed, scheduling retry",
            extra={
                "extra_fields": {
                    "event_id": payload.get("event_id"),
                    "attempt": attempt,
                    "countdown_seconds": countdown,
                    "error": str(exc),
                }
            },
        )
        raise self.retry(exc=exc, countdown=countdown) from exc
    finally:
        clear_log_context()


def enqueue_order_webhook(
    *,
    webhook_url: str,
    merchant_id: str,
    merchant_secret: str,
    order_id: str,
    merchant_order_id: str,
    status: str,
    amount_rub: str,
    amount_usdt: str,
    rate_locked: str,
    receipt_url: str | None = None,
) -> None:
    """Safely enqueue async webhook task without failing the committed DB transaction."""
    payload = build_webhook_payload(
        event_id=f"evt-{uuid4()}",
        order_id=order_id,
        merchant_order_id=merchant_order_id,
        status=status,
        amount_rub=amount_rub,
        amount_usdt=amount_usdt,
        rate_locked=rate_locked,
        receipt_url=receipt_url,
    )
    try:
        deliver_order_webhook.delay(
            webhook_url=webhook_url,
            merchant_id=merchant_id,
            merchant_secret=merchant_secret,
            payload=payload,
        )
    except Exception as exc:
        logger.warning(
            "Failed to enqueue webhook task to Celery broker",
            extra={"extra_fields": {"order_id": order_id, "error": str(exc)}},
        )


async def redeliver_order_webhook_async(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
) -> bool:
    """Fetch order, build fresh webhook payload and enqueue delivery attempt ([MVP] §7.1)."""
    order = (
        await session.execute(select(Order).where(Order.id == order_id))
    ).scalar_one_or_none()
    if not order:
        return False
    from p2p_api.services.orders import dispatch_order_status_webhook

    await dispatch_order_status_webhook(session, settings=settings, order=order)
    return True


@celery_app.task(name="p2p_api.tasks.webhooks.redeliver_order_webhook_task")
def redeliver_order_webhook_task(order_id_str: str) -> bool:
    """Celery task to re-dispatch a webhook for an order."""
    parsed_id = UUID(order_id_str)
    settings = get_settings()

    async def _run() -> bool:
        """Trigger async webhook redelivery within session context."""
        async with get_session_factory()() as session:
            return await redeliver_order_webhook_async(
                session, settings=settings, order_id=parsed_id
            )

    return bool(run_async(_run()))
