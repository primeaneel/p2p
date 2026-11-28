"""Asynchronous Telegram alert dispatching via Celery background workers."""

from __future__ import annotations

import logging
from typing import Any

from p2p_api.core.config import get_settings
from p2p_api.services.notifications import send_telegram_alert
from p2p_api.tasks.celery_app import celery_app, run_async

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="p2p_api.tasks.notifications.dispatch_telegram_notification",
    max_retries=3,
    default_retry_delay=5,
)
def dispatch_telegram_notification(
    self: Any,
    *,
    chat_id: str,
    text: str,
) -> bool:
    """Dispatch Telegram alert to trader with automatic retries on failure."""
    settings = get_settings()
    try:
        success = run_async(
            send_telegram_alert(settings=settings, chat_id=chat_id, text=text)
        )
        if success:
            return True
        raise RuntimeError(
            f"Telegram dispatch returned non-success for chat_id={chat_id}"
        )
    except Exception as exc:
        attempt = int(getattr(self.request, "retries", 0)) + 1
        logger.warning(
            "Telegram notification dispatch failed",
            extra={
                "extra_fields": {
                    "chat_id": chat_id,
                    "attempt": attempt,
                    "error": str(exc),
                }
            },
        )
        if attempt <= self.max_retries:
            raise self.retry(exc=exc, countdown=5 * attempt) from exc
        logger.error(
            "Telegram notification exhausted retries",
            extra={"extra_fields": {"chat_id": chat_id, "error": str(exc)}},
        )
        return False


def enqueue_telegram_notification(*, chat_id: str, text: str) -> None:
    """Safely enqueue async Telegram alert task without blocking request flow."""
    try:
        dispatch_telegram_notification.delay(chat_id=chat_id, text=text)
    except Exception as exc:
        logger.warning(
            "Failed to enqueue telegram notification to Celery broker",
            extra={"extra_fields": {"chat_id": chat_id, "error": str(exc)}},
        )
