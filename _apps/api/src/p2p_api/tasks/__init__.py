"""Celery background workers and periodic order SLA timers."""

from __future__ import annotations

from typing import Any

from p2p_api.tasks.celery_app import celery_app

__all__ = [
    "_heal_stuck_order_states",
    "broadcast_pool_order_notification",
    "celery_app",
    "check_celery_broker_health",
    "cleanup_old_cancellations",
    "deliver_order_webhook",
    "dispatch_telegram_notification",
    "enqueue_order_webhook",
    "enqueue_pool_order_notification",
    "enqueue_telegram_notification",
    "monitor_stale_withdrawals",
    "offline_depleted_traders",
    "process_order_timers",
    "prune_old_webhook_deliveries",
    "record_webhook_delivery",
    "record_webhook_delivery_async",
    "redeliver_order_webhook_async",
    "redeliver_order_webhook_task",
    "refresh_exchange_rate_cache",
    "refresh_rate_cache_task",
    "reset_daily_bank_limits",
    "run_async",
    "run_maintenance_cycle",
    "run_maintenance_task",
    "run_order_timers_cycle",
    "snapshot_platform_metrics",
    "snapshot_platform_metrics_task",
    "unlock_expired_insurance_deposits",
]


def __getattr__(name: str) -> Any:
    if name in {"celery_app", "check_celery_broker_health", "run_async"}:
        import p2p_api.tasks.celery_app as c

        return getattr(c, name)
    if name in {
        "cleanup_old_cancellations",
        "monitor_stale_withdrawals",
        "offline_depleted_traders",
        "prune_old_webhook_deliveries",
        "refresh_exchange_rate_cache",
        "refresh_rate_cache_task",
        "reset_daily_bank_limits",
        "run_maintenance_cycle",
        "run_maintenance_task",
        "snapshot_platform_metrics",
        "snapshot_platform_metrics_task",
        "unlock_expired_insurance_deposits",
    }:
        import p2p_api.tasks.maintenance as m

        return getattr(m, name)
    if name in {
        "broadcast_pool_order_notification",
        "dispatch_telegram_notification",
        "enqueue_pool_order_notification",
        "enqueue_telegram_notification",
    }:
        import p2p_api.tasks.notifications as n

        return getattr(n, name)
    if name in {
        "_heal_stuck_order_states",
        "process_order_timers",
        "run_order_timers_cycle",
    }:
        import p2p_api.tasks.timers as t

        return getattr(t, name)
    if name in {
        "deliver_order_webhook",
        "enqueue_order_webhook",
        "record_webhook_delivery",
        "record_webhook_delivery_async",
        "redeliver_order_webhook_async",
        "redeliver_order_webhook_task",
    }:
        import p2p_api.tasks.webhooks as w

        return getattr(w, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
