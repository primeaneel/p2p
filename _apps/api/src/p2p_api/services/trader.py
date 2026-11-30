"""Trader workspace service: balances, shift toggle, bank profiles, and order pool."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from p2p_domain.enums import (
    AccountType,
    LedgerDirection,
    LedgerReferenceType,
    OrderStatus,
    OwnerType,
)
from p2p_domain.exceptions import (
    InsufficientBalanceError,
    InvalidOrderStateError,
    InvalidPayloadError,
    ResourceNotFoundError,
)
from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Dispute,
    DisputeMessage,
    Order,
    Receipt,
    ReceiptVerificationStatus,
    Trader,
    TraderBankAccount,
)
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    post_transaction,
)
from p2p_api.services.storage import S3ReceiptStorage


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


async def open_trader_dispute(
    session: AsyncSession,
    *,
    settings: Settings,
    trader_id: UUID,
    order_id: UUID,
    reason: str,
    pdf_bytes: bytes,
    mime_type: str = "application/pdf",
    comment: str | None = None,
) -> tuple[Dispute, Order, str]:
    """Appeal an expired order as trader by providing bank receipt proof ([MVP] §4.2, docs/API_CONTRACTS.md)."""
    if not pdf_bytes or not mime_type.startswith("application/pdf"):
        raise InvalidPayloadError(
            "A valid PDF receipt is required to appeal an expired order"
        )

    order = (
        await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
    ).scalar_one_or_none()
    if order is None or order.trader_id != trader_id:
        raise ResourceNotFoundError("Order not found or not assigned to trader")

    if order.status not in (OrderStatus.EXPIRED.value, OrderStatus.ON_HOLD.value):
        raise InvalidOrderStateError(
            f"Trader can only open dispute on expired or on_hold orders, current status is '{order.status}'"
        )

    # Upload receipt to S3/MinIO
    storage = S3ReceiptStorage(settings)
    storage_key = await storage.upload_receipt_pdf(
        order_id=order.id,
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
    )
    receipt_url = await storage.get_presigned_receipt_url(storage_key)

    receipt = Receipt(
        order_id=order.id,
        mime_type=mime_type,
        storage_key=storage_key,
        verification_status=ReceiptVerificationStatus.PENDING.value,
    )
    session.add(receipt)

    # Re-reserve trader escrow if available
    trader_avail = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_AVAILABLE,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    trader_frozen = await get_or_create_account(
        session,
        account_type=AccountType.TRADER_FROZEN,
        owner_type=OwnerType.TRADER,
        owner_id=trader_id,
    )
    t_hold = min(trader_avail.balance_usdt, order.amount_usdt)
    if t_hold > ZERO_USDT:
        await post_transaction(
            session,
            lines=[
                LedgerLine(trader_avail.id, LedgerDirection.DEBIT, t_hold),
                LedgerLine(trader_frozen.id, LedgerDirection.CREDIT, t_hold),
            ],
            reference_type=LedgerReferenceType.DISPUTE,
            reference_id=order.id,
            idempotency_key=f"dispute:{order.id}:trader_re_reserve",
        )

    # Re-reserve user escrow if available
    if order.user_id is not None:
        user_avail = await get_or_create_account(
            session,
            account_type=AccountType.USER_AVAILABLE,
            owner_type=OwnerType.USER,
            owner_id=order.user_id,
        )
        user_frozen = await get_or_create_account(
            session,
            account_type=AccountType.USER_FROZEN,
            owner_type=OwnerType.USER,
            owner_id=order.user_id,
        )
        total_user_held = quantize_usdt(order.amount_usdt + order.platform_fee_usdt)
        u_hold = min(user_avail.balance_usdt, total_user_held)
        if u_hold > ZERO_USDT:
            await post_transaction(
                session,
                lines=[
                    LedgerLine(user_avail.id, LedgerDirection.DEBIT, u_hold),
                    LedgerLine(user_frozen.id, LedgerDirection.CREDIT, u_hold),
                ],
                reference_type=LedgerReferenceType.DISPUTE,
                reference_id=order.id,
                idempotency_key=f"dispute:{order.id}:user_re_reserve",
            )

    order.status = OrderStatus.DISPUTE.value
    dispute = Dispute(
        order_id=order.id,
        opened_by="trader",
        reason=reason.strip(),
        verdict=None,
    )
    session.add(dispute)
    await session.flush()

    if comment and comment.strip():
        msg = DisputeMessage(
            dispute_id=dispute.id,
            sender_type="trader",
            sender_id=str(trader_id),
            message=comment.strip(),
            attachment_storage_key=storage_key,
        )
        session.add(msg)

    await record_audit_log(
        session,
        actor_type="trader",
        actor_id=str(trader_id),
        action="order.dispute_opened",
        order_id=order.id,
        trader_id=trader_id,
        payload={"reason": reason, "receipt_storage_key": storage_key},
    )
    await session.commit()
    await session.refresh(dispute)
    await session.refresh(order)
    return dispute, order, receipt_url
