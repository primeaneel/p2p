"""Asynchronous merchant webhook delivery with exponential backoff (5s, 30s, 2m, 10m, 1h)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from p2p_domain.security import compute_hmac_sha256
from p2p_observability.logging import bind_log_context, clear_log_context

from p2p_api.core.config import get_settings
from p2p_api.tasks.celery_app import celery_app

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
    bind_log_context(order_id=order_id, merchant_id=merchant_id)

    raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    signature = compute_hmac_sha256(secret=merchant_secret, raw_body=raw_body)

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
        if 200 <= response.status_code < 300:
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
        attempt = int(getattr(self.request, "retries", 0))
        if attempt >= len(WEBHOOK_RETRY_DELAYS_SECONDS):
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
        countdown = WEBHOOK_RETRY_DELAYS_SECONDS[attempt]
        logger.warning(
            "Webhook delivery failed, scheduling retry",
            extra={
                "extra_fields": {
                    "event_id": payload.get("event_id"),
                    "attempt": attempt + 1,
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
