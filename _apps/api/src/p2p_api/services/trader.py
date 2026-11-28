"""Trader workspace service: balances, shift toggle, bank profiles, and order pool."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from p2p_domain.exceptions import (
    InsufficientBalanceError,
    InvalidOrderStateError,
    InvalidPayloadError,
    ResourceNotFoundError,
)
from p2p_domain.finance import ZERO_USDT, quantize_rub
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    AccountType,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    TraderBankAccount,
)
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import get_or_create_account


@dataclass(frozen=True, slots=True)
class TraderBalances:
    available_usdt: Decimal
    frozen_usdt: Decimal
    insurance_usdt: Decimal


async def get_trader_balances(
    session: AsyncSession,
    *,
    trader_id: UUID,
) -> TraderBalances:
    """Fetch trader's segmented Available, Frozen, and Insurance Deposit USDT balances."""
    available = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    insurance = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_INSURANCE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    return TraderBalances(
        available_usdt=available.balance_usdt,
        frozen_usdt=frozen.balance_usdt,
        insurance_usdt=insurance.balance_usdt,
    )


async def set_trader_shift(
    session: AsyncSession,
    *,
    settings: Settings,
    trader_id: UUID,
    is_online: bool,
    min_order_rub: Decimal | None = None,
    max_order_rub: Decimal | None = None,
    now: datetime | None = None,
) -> Trader:
    """Toggle trader shift online/offline and update optional traffic amount filters."""
    current_time = now or datetime.now(UTC)
    trader = (
        await session.execute(
            select(Trader).where(Trader.id == trader_id).with_for_update()
        )
    ).scalar_one_or_none()
    if trader is None:
        raise ResourceNotFoundError("Trader not found")
    if trader.is_banned:
        raise InvalidOrderStateError("Banned trader cannot change shift status")

    if min_order_rub is not None:
        normalized_min = quantize_rub(min_order_rub)
        if normalized_min < settings.starter_min_order_rub:
            raise InvalidPayloadError(
                f"min_order_rub must be >= {settings.starter_min_order_rub}"
            )
        trader.min_order_rub = normalized_min
    if max_order_rub is not None:
        normalized_max = quantize_rub(max_order_rub)
        if normalized_max > settings.starter_max_order_rub:
            raise InvalidPayloadError(
                f"max_order_rub must be <= {settings.starter_max_order_rub}"
            )
        trader.max_order_rub = normalized_max
    if trader.min_order_rub > trader.max_order_rub:
        raise InvalidPayloadError("min_order_rub cannot exceed max_order_rub")

    if is_online:
        available = await get_or_create_account(
            session,
            account_type=AccountType.TRADER_AVAILABLE,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
        )
        if available.balance_usdt < settings.trader_min_available_usdt:
            raise InsufficientBalanceError(
                f"Minimum available balance {settings.trader_min_available_usdt} USDT required to go online"
            )
        active_bank = (
            await session.execute(
                select(TraderBankAccount.id)
                .where(
                    TraderBankAccount.trader_id == trader.id,
                    TraderBankAccount.is_active.is_(True),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if active_bank is None:
            raise InvalidOrderStateError(
                "At least one active bank account is required to go online"
            )

        trader.consecutive_skips = 0
        trader.insurance_locked_until = None
    else:
        insurance = await get_or_create_account(
            session,
            account_type=AccountType.TRADER_INSURANCE,
            owner_type=OwnerType.TRADER,
            owner_id=trader.id,
        )
        if insurance.balance_usdt > ZERO_USDT:
            trader.insurance_locked_until = current_time + timedelta(
                days=settings.insurance_lock_days
            )

    trader.is_online = is_online
    await record_audit_log(
        session,
        actor_type=OwnerType.TRADER.value,
        actor_id=str(trader.id),
        action="trader.shift_updated",
        trader_id=trader.id,
        payload={
            "is_online": is_online,
            "min_order_rub": str(trader.min_order_rub),
            "max_order_rub": str(trader.max_order_rub),
        },
    )
    await session.commit()
    await session.refresh(trader)
    return trader


async def upsert_trader_bank_account(
    session: AsyncSession,
    *,
    trader_id: UUID,
    bank_name: str,
    account_label: str,
    daily_limit_rub: Decimal,
    now: datetime | None = None,
) -> TraderBankAccount:
    """Create or replace the single active Starter [MVP] bank profile for a trader."""
    current_time = now or datetime.now(UTC)
    normalized_limit = quantize_rub(daily_limit_rub)
    if normalized_limit <= Decimal("0.00"):
        raise InvalidPayloadError("daily_limit_rub must be positive")

    existing_active = list(
        (
            await session.execute(
                select(TraderBankAccount)
                .where(
                    TraderBankAccount.trader_id == trader_id,
                    TraderBankAccount.is_active.is_(True),
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    # Starter [MVP] tier allows at most 1 active bank profile at a time.
    for acc in existing_active:
        acc.is_active = False

    bank_account = TraderBankAccount(
        trader_id=trader_id,
        bank_name=bank_name.strip(),
        account_label=account_label.strip(),
        daily_limit_rub=normalized_limit,
        daily_used_rub=Decimal("0.00"),
        daily_reset_at=current_time,
        is_active=True,
    )
    session.add(bank_account)
    await session.flush()
    await record_audit_log(
        session,
        actor_type=OwnerType.TRADER.value,
        actor_id=str(trader_id),
        action="trader.bank_profile_saved",
        trader_id=trader_id,
        payload={
            "bank_account_id": str(bank_account.id),
            "bank_name": bank_account.bank_name,
            "daily_limit_rub": str(bank_account.daily_limit_rub),
        },
    )
    await session.commit()
    await session.refresh(bank_account)
    return bank_account


async def list_trader_bank_accounts(
    session: AsyncSession,
    *,
    trader_id: UUID,
) -> list[TraderBankAccount]:
    """List trader's bank profiles ordered by newest first."""
    stmt = (
        select(TraderBankAccount)
        .where(TraderBankAccount.trader_id == trader_id)
        .order_by(TraderBankAccount.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_order_pool(
    session: AsyncSession,
    *,
    settings: Settings,
    trader: Trader,
    min_amount_rub: Decimal | None = None,
    max_amount_rub: Decimal | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> list[Order]:
    """Return FCFS pool of active created orders matching Starter & trader filters."""
    current_time = now or datetime.now(UTC)
    lower = max(
        settings.starter_min_order_rub,
        trader.min_order_rub,
        quantize_rub(min_amount_rub) if min_amount_rub is not None else Decimal("0.00"),
    )
    upper = min(
        settings.starter_max_order_rub,
        trader.max_order_rub,
        quantize_rub(max_amount_rub)
        if max_amount_rub is not None
        else settings.starter_max_order_rub,
    )
    if lower > upper:
        return []

    stmt = (
        select(Order)
        .where(
            Order.status == OrderStatus.CREATED.value,
            Order.expires_at > current_time,
            Order.amount_rub >= lower,
            Order.amount_rub <= upper,
        )
        .order_by(Order.created_at.asc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_trader_orders(
    session: AsyncSession,
    *,
    trader_id: UUID,
    status_filter: OrderStatus | None = None,
    limit: int = 50,
) -> list[Order]:
    """List orders assigned to the trader."""
    stmt = select(Order).where(Order.trader_id == trader_id)
    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter.value)
    stmt = stmt.order_by(Order.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_trader_order(
    session: AsyncSession,
    *,
    trader_id: UUID,
    order_id: UUID,
) -> Order:
    """Return a single order assigned to the authenticated trader."""
    stmt = select(Order).where(Order.id == order_id, Order.trader_id == trader_id)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise ResourceNotFoundError("Order not found or not assigned to trader")
    return order


async def update_trader_telegram(
    session: AsyncSession,
    *,
    trader_id: UUID,
    telegram_chat_id: str | None,
) -> Trader:
    """Link or unlink Telegram chat ID for order notifications ([MVP] §4.2)."""
    trader = (
        await session.execute(
            select(Trader).where(Trader.id == trader_id).with_for_update()
        )
    ).scalar_one_or_none()
    if trader is None:
        raise ResourceNotFoundError("Trader not found")
    clean_id = telegram_chat_id.strip() if telegram_chat_id else None
    trader.telegram_chat_id = clean_id
    await session.commit()
    await session.refresh(trader)
    return trader
