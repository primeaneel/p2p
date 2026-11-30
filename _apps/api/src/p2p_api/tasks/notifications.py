"""Asynchronous Telegram alert dispatching via Celery background workers."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select

from p2p_api.core.config import get_settings
from p2p_api.db.models import Order, OrderStatus
from p2p_api.db.session import get_session_factory
from p2p_api.services.notifications import (
    notify_online_traders_pool_order,
    send_telegram_alert,
)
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


@celery_app.task(
    bind=True,
    name="p2p_api.tasks.notifications.broadcast_pool_order_notification",
    max_retries=2,
    default_retry_delay=5,
)
def broadcast_pool_order_notification(
    self: Any,
    *,
    order_id: str,
) -> int:
    """Broadcast Telegram alert to online eligible traders for a new order in pool."""
    settings = get_settings()

    async def _broadcast() -> int:
        """Fetch order and broadcast Telegram notification to online pool traders."""
        try:
            parsed_id = UUID(order_id)
        except Exception:
            return 0
        async with get_session_factory()() as session:
            order = (
                await session.execute(select(Order).where(Order.id == parsed_id))
            ).scalar_one_or_none()
            if order is None or order.status != OrderStatus.CREATED.value:
                return 0
            return await notify_online_traders_pool_order(
                session, settings=settings, order=order
            )

    try:
        return int(run_async(_broadcast()))
    except Exception as exc:
        attempt = int(getattr(self.request, "retries", 0)) + 1
        logger.warning(
            "Pool order notification broadcast failed",
            extra={
                "extra_fields": {
                    "order_id": order_id,
                    "attempt": attempt,
                    "error": str(exc),
                }
            },
        )
        if attempt <= self.max_retries:
            raise self.retry(exc=exc, countdown=5 * attempt) from exc
        return 0


def enqueue_pool_order_notification(*, order_id: str) -> None:
    """Safely enqueue async pool order broadcast task without blocking request flow."""
    try:
        broadcast_pool_order_notification.delay(order_id=order_id)
    except Exception as exc:
        logger.warning(
            "Failed to enqueue pool order notification to Celery broker",
            extra={"extra_fields": {"order_id": order_id, "error": str(exc)}},
        )
