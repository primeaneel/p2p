"""Celery background workers and periodic order SLA timers."""

from __future__ import annotations

from typing import Any

from p2p_api.tasks.celery_app import celery_app

__all__ = [
    "celery_app",
    "cleanup_old_cancellations",
    "deliver_order_webhook",
    "dispatch_telegram_notification",
    "enqueue_order_webhook",
    "enqueue_telegram_notification",
    "process_order_timers",
    "record_webhook_delivery",
    "refresh_exchange_rate_cache",
    "refresh_rate_cache_task",
    "reset_daily_bank_limits",
    "run_maintenance_cycle",
    "run_maintenance_task",
    "run_order_timers_cycle",
    "unlock_expired_insurance_deposits",
]


def __getattr__(name: str) -> Any:
    if name in {
        "cleanup_old_cancellations",
        "refresh_exchange_rate_cache",
        "refresh_rate_cache_task",
        "reset_daily_bank_limits",
        "run_maintenance_cycle",
        "run_maintenance_task",
        "unlock_expired_insurance_deposits",
    }:
        import p2p_api.tasks.maintenance as m

        return getattr(m, name)
    if name in {"dispatch_telegram_notification", "enqueue_telegram_notification"}:
        import p2p_api.tasks.notifications as n

        return getattr(n, name)
    if name in {"process_order_timers", "run_order_timers_cycle"}:
        import p2p_api.tasks.timers as t

        return getattr(t, name)
    if name in {
        "deliver_order_webhook",
        "enqueue_order_webhook",
        "record_webhook_delivery",
    }:
        import p2p_api.tasks.webhooks as w

        return getattr(w, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
