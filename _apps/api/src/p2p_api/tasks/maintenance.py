"""Periodic maintenance tasks: daily bank limit resets, deposit unlocking, cancellation pruning, and rate cache warming."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import OwnerType, Trader, TraderBankAccount, TraderCancellation
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_session_factory
from p2p_api.services.audit import record_audit_log
from p2p_api.services.rate_provider import RateProvider
from p2p_api.tasks.celery_app import celery_app, run_async

logger = logging.getLogger(__name__)


async def reset_daily_bank_limits(session: AsyncSession, *, now: datetime) -> int:
    """Reset daily used turnover for accounts where reset date is before start of current UTC day."""
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = (
        select(TraderBankAccount)
        .where(
            TraderBankAccount.daily_reset_at < start_of_today,
            TraderBankAccount.daily_used_rub > Decimal("0.00"),
        )
        .with_for_update(skip_locked=True)
        .limit(500)
    )
    accounts = list((await session.execute(stmt)).scalars().all())
    for account in accounts:
        account.daily_used_rub = Decimal("0.00")
        account.daily_reset_at = now
    if accounts:
        await session.commit()
    return len(accounts)


async def unlock_expired_insurance_deposits(
    session: AsyncSession, *, now: datetime
) -> int:
    """Clear expired insurance lock timestamp and log audit event ([MVP] §2.2 3-7 days lock)."""
    stmt = (
        select(Trader)
        .where(
            Trader.insurance_locked_until.is_not(None),
            Trader.insurance_locked_until <= now,
        )
        .with_for_update(skip_locked=True)
        .limit(100)
    )
    traders = list((await session.execute(stmt)).scalars().all())
    for trader in traders:
        trader.insurance_locked_until = None
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="trader.insurance_unlocked",
            trader_id=trader.id,
            payload={"reason": "insurance_lock_expired"},
        )
    if traders:
        await session.commit()
    return len(traders)


async def cleanup_old_cancellations(
    session: AsyncSession, *, max_age_hours: int = 24, now: datetime
) -> int:
    """Prune historical cancellation records older than 24 hours past the 1-hour anti-sabotage window."""
    cutoff = now - timedelta(hours=max_age_hours)
    stmt = delete(TraderCancellation).where(TraderCancellation.created_at < cutoff)
    result = await session.execute(stmt)
    await session.commit()
    rowcount = getattr(result, "rowcount", 0)
    return int(rowcount or 0)


async def refresh_exchange_rate_cache(
    *,
    settings: Settings | None = None,
    redis_client: Redis | None = None,
) -> Decimal:
    """Fetch external rate and refresh Redis cache rate:usdt_rub:latest."""
    resolved_settings = settings or get_settings()
    own_redis = False
    client = redis_client
    if client is None:
        client = get_redis_client()
        own_redis = True

    try:
        provider = RateProvider(settings=resolved_settings, redis_client=client)
        rate = await provider.get_usdt_rub_rate(force_refresh=True)
        logger.info(
            "Exchange rate cache refreshed",
            extra={"extra_fields": {"rate": str(rate)}},
        )
        return rate
    finally:
        if own_redis and client is not None:
            await client.aclose()


async def run_maintenance_cycle() -> dict[str, Any]:
    """Execute full periodic platform maintenance cycle."""
    now = datetime.now(UTC)
    session_factory = get_session_factory()
    async with session_factory() as session:
        daily_limits_reset = await reset_daily_bank_limits(session, now=now)
        insurance_unlocked = await unlock_expired_insurance_deposits(session, now=now)
        cancellations_cleaned = await cleanup_old_cancellations(session, now=now)

    return {
        "daily_limits_reset": daily_limits_reset,
        "insurance_unlocked": insurance_unlocked,
        "cancellations_cleaned": cancellations_cleaned,
    }


@celery_app.task(name="p2p_api.tasks.maintenance.run_maintenance_task")
def run_maintenance_task() -> dict[str, Any]:
    """Celery Beat task for periodic database maintenance and cleanup."""
    summary = run_async(run_maintenance_cycle())
    logger.info("Maintenance task cycle completed", extra={"extra_fields": summary})
    return summary


@celery_app.task(name="p2p_api.tasks.maintenance.refresh_rate_cache_task")
def refresh_rate_cache_task() -> str:
    """Celery Beat task refreshing exchange rate in Redis cache."""
    rate = run_async(refresh_exchange_rate_cache())
    return str(rate)
