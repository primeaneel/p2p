"""Periodic maintenance tasks: daily bank limit resets, deposit unlocking, cancellation pruning, and rate cache warming."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from p2p_domain.finance import quantize_usdt
from redis.asyncio import Redis
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import (
    Account,
    AccountType,
    LedgerEntry,
    OwnerType,
    Trader,
    TraderBankAccount,
    TraderCancellation,
    WebhookDelivery,
    Withdrawal,
    WithdrawalStatus,
)
from p2p_api.db.redis import CIRCUIT_BREAKER_KEY, get_redis_client
from p2p_api.db.session import get_session_factory
from p2p_api.services.alerting import OpsAlertService
from p2p_api.services.audit import record_audit_log
from p2p_api.services.rate_provider import RateProvider
from p2p_api.tasks.celery_app import celery_app, run_async
from p2p_api.tasks.notifications import enqueue_telegram_notification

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


async def prune_old_webhook_deliveries(
    session: AsyncSession, *, max_age_days: int = 14, now: datetime
) -> int:
    """Prune successful webhook delivery records older than retention window (14 days)."""
    cutoff = now - timedelta(days=max_age_days)
    stmt = delete(WebhookDelivery).where(
        WebhookDelivery.is_success.is_(True),
        WebhookDelivery.created_at < cutoff,
    )
    result = await session.execute(stmt)
    await session.commit()
    rowcount = getattr(result, "rowcount", 0)
    return int(rowcount or 0)


async def offline_depleted_traders(
    session: AsyncSession, *, min_balance_usdt: Decimal
) -> int:
    """Auto-offline active online traders whose TRADER_AVAILABLE balance is below min_balance_usdt ([MVP] §4.1)."""
    stmt = (
        select(Trader, Account.balance_usdt)
        .outerjoin(
            Account,
            (Account.owner_id == Trader.id)
            & (Account.account_type == AccountType.TRADER_AVAILABLE.value),
        )
        .where(
            Trader.is_online.is_(True),
            (Account.balance_usdt.is_(None))
            | (Account.balance_usdt < min_balance_usdt),
        )
        .limit(100)
    )
    rows = list((await session.execute(stmt)).all())
    for trader, balance in rows:
        trader.is_online = False
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="trader.auto_offline",
            trader_id=trader.id,
            payload={
                "reason": "balance_below_minimum",
                "available_usdt": str(balance) if balance is not None else "0.000000",
                "threshold_usdt": str(min_balance_usdt),
            },
        )
    if rows:
        await session.commit()
        for trader, balance in rows:
            if trader.telegram_chat_id:
                bal_str = f"{balance:.2f}" if balance is not None else "0.00"
                enqueue_telegram_notification(
                    chat_id=trader.telegram_chat_id,
                    text=(
                        f"Смена завершена автоматически: доступный баланс "
                        f"({bal_str} USDT) ниже минимального порога "
                        f"({min_balance_usdt:.2f} USDT)."
                    ),
                )
    return len(rows)


async def monitor_stale_withdrawals(
    session: AsyncSession, *, max_pending_hours: int = 24, now: datetime
) -> int:
    """Detect pending withdrawals exceeding settlement SLA (24h) and log structured warning."""
    cutoff = now - timedelta(hours=max_pending_hours)
    stmt = (
        select(Withdrawal)
        .where(
            Withdrawal.status == WithdrawalStatus.PENDING.value,
            Withdrawal.created_at <= cutoff,
        )
        .limit(100)
    )
    stale_withdrawals = list((await session.execute(stmt)).scalars().all())
    for w in stale_withdrawals:
        logger.warning(
            "Pending withdrawal exceeds settlement SLA",
            extra={
                "extra_fields": {
                    "withdrawal_id": str(w.id),
                    "owner_type": w.owner_type,
                    "owner_id": str(w.owner_id),
                    "amount_usdt": str(w.amount_usdt),
                    "created_at": w.created_at.isoformat(),
                }
            },
        )
    return len(stale_withdrawals)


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
    settings = get_settings()
    session_factory = get_session_factory()
    async with session_factory() as session:
        daily_limits_reset = await reset_daily_bank_limits(session, now=now)
        insurance_unlocked = await unlock_expired_insurance_deposits(session, now=now)
        cancellations_cleaned = await cleanup_old_cancellations(session, now=now)
        webhooks_pruned = await prune_old_webhook_deliveries(session, now=now)
        depleted_traders_offlined = await offline_depleted_traders(
            session, min_balance_usdt=settings.trader_min_available_usdt
        )
        stale_withdrawals = await monitor_stale_withdrawals(session, now=now)

    return {
        "daily_limits_reset": daily_limits_reset,
        "insurance_unlocked": insurance_unlocked,
        "cancellations_cleaned": cancellations_cleaned,
        "webhooks_pruned": webhooks_pruned,
        "depleted_traders_offlined": depleted_traders_offlined,
        "stale_withdrawals": stale_withdrawals,
    }


PLATFORM_METRICS_CACHE_KEY = "platform:metrics:summary"


async def snapshot_platform_metrics(
    session: AsyncSession,
    *,
    redis_client: Redis | None = None,
) -> dict[str, Any]:
    """Aggregate platform volume & fees and cache in Redis for rapid dashboard reads ([MVP] §7.3)."""
    from p2p_api.services.admin import get_platform_pnl_report

    report = await get_platform_pnl_report(session)
    summary: dict[str, Any] = {
        "paid_orders_count": report.paid_orders_count,
        "total_volume_rub": f"{report.total_volume_rub:.2f}",
        "total_volume_usdt": f"{report.total_volume_usdt:.6f}",
        "total_platform_fees_usdt": f"{report.total_platform_fees_usdt:.6f}",
        "total_trader_spreads_usdt": f"{report.total_trader_spreads_usdt:.6f}",
        "total_withdrawal_fees_usdt": f"{report.total_withdrawal_fees_usdt:.6f}",
        "platform_fee_account_balance_usdt": f"{report.platform_fee_account_balance_usdt:.6f}",
    }

    client = redis_client
    own_redis = False
    if client is None:
        client = get_redis_client()
        own_redis = True

    try:
        if client is not None:
            await client.set(
                PLATFORM_METRICS_CACHE_KEY,
                json.dumps(summary),
                ex=600,
            )
            logger.info("Platform metrics summary snapshot cached in Redis")
    finally:
        if own_redis and client is not None:
            await client.aclose()

    return summary


@celery_app.task(name="p2p_api.tasks.maintenance.run_maintenance_task")
def run_maintenance_task() -> dict[str, Any]:
    """Celery Beat task for periodic database maintenance and cleanup."""
    summary = run_async(run_maintenance_cycle())
    logger.info("Maintenance task cycle completed", extra={"extra_fields": summary})
    return summary


@celery_app.task(name="p2p_api.tasks.maintenance.snapshot_platform_metrics_task")
def snapshot_platform_metrics_task() -> dict[str, Any]:
    """Celery Beat task caching platform metrics and turnover in Redis."""

    async def _run() -> dict[str, Any]:
        """Snapshot platform metrics asynchronously inside database session."""
        async with get_session_factory()() as session:
            return await snapshot_platform_metrics(session)

    return dict(run_async(_run()))


@celery_app.task(name="p2p_api.tasks.maintenance.refresh_rate_cache_task")
def refresh_rate_cache_task() -> str:
    """Celery Beat task refreshing exchange rate in Redis cache."""
    rate = run_async(refresh_exchange_rate_cache())
    return str(rate)


LEDGER_AUDIT_STATUS_KEY = "platform:ledger_audit:latest"


async def audit_ledger_invariants(
    session: AsyncSession,
    *,
    redis_client: Redis | None = None,
) -> dict[str, Any]:
    """Verify double-entry ledger balance SUM(debit) == SUM(credit) and account balance parity.

    If an invariant breach or balance drift is detected, activates the Redis Circuit Breaker
    and emits a critical P1 alert.
    """

    global_stmt = select(
        func.coalesce(
            func.sum(
                case(
                    (LedgerEntry.direction == "DEBIT", LedgerEntry.amount_usdt),
                    else_=0,
                )
            ),
            Decimal("0"),
        ),
        func.coalesce(
            func.sum(
                case(
                    (LedgerEntry.direction == "CREDIT", LedgerEntry.amount_usdt),
                    else_=0,
                )
            ),
            Decimal("0"),
        ),
    )
    res = (await session.execute(global_stmt)).one()
    total_debit = quantize_usdt(Decimal(str(res[0])))
    total_credit = quantize_usdt(Decimal(str(res[1])))
    is_balanced = total_debit == total_credit

    parity_stmt = (
        select(
            Account.id,
            Account.account_type,
            Account.owner_key,
            Account.balance_usdt,
            func.coalesce(
                func.sum(
                    case(
                        (LedgerEntry.direction == "CREDIT", LedgerEntry.amount_usdt),
                        else_=-LedgerEntry.amount_usdt,
                    )
                ),
                Decimal("0"),
            ).label("computed_balance"),
        )
        .outerjoin(LedgerEntry, Account.id == LedgerEntry.account_id)
        .where(Account.owner_type != OwnerType.EXTERNAL.value)
        .group_by(
            Account.id, Account.account_type, Account.owner_key, Account.balance_usdt
        )
        .having(
            Account.balance_usdt
            != func.coalesce(
                func.sum(
                    case(
                        (LedgerEntry.direction == "CREDIT", LedgerEntry.amount_usdt),
                        else_=-LedgerEntry.amount_usdt,
                    )
                ),
                Decimal("0"),
            )
        )
    )
    discrepancies = list((await session.execute(parity_stmt)).all())
    accounts_drift_count = len(discrepancies)

    healthy = is_balanced and (accounts_drift_count == 0)
    audit_summary: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "healthy": healthy,
        "total_debit_usdt": f"{total_debit:.6f}",
        "total_credit_usdt": f"{total_credit:.6f}",
        "accounts_drift_count": accounts_drift_count,
        "circuit_breaker_active": not healthy,
    }

    client = redis_client
    own_redis = False
    if client is None:
        client = get_redis_client()
        own_redis = True

    try:
        if client is not None:
            if not healthy:
                logger.critical(
                    "P1 ALERT: Financial ledger invariant breached! Triggering Circuit Breaker: %s",
                    audit_summary,
                )
                await client.set(CIRCUIT_BREAKER_KEY, "1")
                try:
                    alert_service = OpsAlertService(get_settings())
                    await alert_service.send_ops_alert(
                        title="P1 Alert: Ledger Invariant Defect",
                        message=(
                            "Financial ledger invariant breach! SUM(debit) != SUM(credit) or account balance drift. "
                            "Circuit Breaker ACTIVATED."
                        ),
                        severity="critical",
                        context=audit_summary,
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to dispatch ops alert for circuit breaker: %s",
                        exc,
                    )
            else:
                await client.set(
                    LEDGER_AUDIT_STATUS_KEY,
                    json.dumps(audit_summary),
                    ex=3600,
                )
    finally:
        if own_redis and client is not None:
            await client.aclose()

    return audit_summary


@celery_app.task(name="p2p_api.tasks.maintenance.audit_ledger_invariants_task")
def audit_ledger_invariants_task() -> dict[str, Any]:
    """Periodic Celery Beat task auditing financial ledger integrity with circuit breaker protection."""

    async def _run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            return await audit_ledger_invariants(session)

    return dict(run_async(_run()))
