"""Merchant Portal service: balances, conversion/turnover analytics, and order registry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.db.models import (
    AccountType,
    Order,
    OrderStatus,
    OwnerType,
)
from p2p_api.services.ledger import get_or_create_account


@dataclass(frozen=True, slots=True)
class PeriodAnalytics:
    total_orders: int
    paid_orders: int
    conversion_rate: Decimal
    turnover_rub: Decimal
    turnover_usdt: Decimal


@dataclass(frozen=True, slots=True)
class MerchantAnalytics:
    daily: PeriodAnalytics
    monthly: PeriodAnalytics


@dataclass(frozen=True, slots=True)
class MerchantBalances:
    available_usdt: Decimal
    frozen_usdt: Decimal


async def get_merchant_balances(
    session: AsyncSession,
    *,
    merchant_id: UUID,
) -> MerchantBalances:
    """Fetch merchant's available and frozen USDT balances."""
    available = await get_or_create_account(
        session,
        account_type=AccountType.MERCHANT_AVAILABLE,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant_id,
    )
    frozen = await get_or_create_account(
        session,
        account_type=AccountType.MERCHANT_FROZEN,
        owner_type=OwnerType.MERCHANT,
        owner_id=merchant_id,
    )
    return MerchantBalances(
        available_usdt=available.balance_usdt,
        frozen_usdt=frozen.balance_usdt,
    )


def _as_utc(dt: datetime) -> datetime:
    """Normalize datetime to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _compute_period_analytics(orders: list[Order], since: datetime) -> PeriodAnalytics:
    """Compute volume, turnover, and conversion metrics for orders created after given cutoff."""
    window = [o for o in orders if _as_utc(o.created_at) >= since]
    total = len(window)
    paid = [o for o in window if o.status == OrderStatus.PAID.value]
    paid_count = len(paid)
    turnover_rub = quantize_rub(
        sum((o.amount_rub for o in paid), start=Decimal("0.00"))
    )
    turnover_usdt = quantize_usdt(sum((o.amount_usdt for o in paid), start=ZERO_USDT))
    conversion = (
        quantize_usdt(Decimal(paid_count) / Decimal(total)) if total > 0 else ZERO_USDT
    )
    return PeriodAnalytics(
        total_orders=total,
        paid_orders=paid_count,
        conversion_rate=conversion,
        turnover_rub=turnover_rub,
        turnover_usdt=turnover_usdt,
    )


async def get_merchant_analytics(
    session: AsyncSession,
    *,
    merchant_id: UUID,
    now: datetime | None = None,
) -> MerchantAnalytics:
    """Compute daily (24h) and monthly (30d) conversion and turnover counters."""
    current_time = now or datetime.now(UTC)
    month_start = current_time - timedelta(days=30)
    day_start = current_time - timedelta(days=1)

    stmt = select(Order).where(
        Order.merchant_id == merchant_id,
        Order.created_at >= month_start,
    )
    orders = list((await session.execute(stmt)).scalars().all())
    return MerchantAnalytics(
        daily=_compute_period_analytics(orders, day_start),
        monthly=_compute_period_analytics(orders, month_start),
    )


async def list_merchant_orders(
    session: AsyncSession,
    *,
    merchant_id: UUID,
    status_filter: OrderStatus | None = None,
    query_id: str | None = None,
    limit: int = 50,
) -> list[Order]:
    """List merchant orders with optional status or merchant_order_id prefix/exact search."""
    stmt = select(Order).where(Order.merchant_id == merchant_id)
    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter.value)
    if query_id:
        stmt = stmt.where(Order.merchant_order_id.ilike(f"%{query_id.strip()}%"))
    stmt = stmt.order_by(Order.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())
