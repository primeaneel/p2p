"""Trader workspace service: balances, shift toggle, bank profiles, order pool, and execution lifecycle."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from p2p_domain.enums import (
    AccountType,
    LedgerDirection,
    LedgerReferenceType,
    OrderStatus,
    OwnerType,
)
from p2p_domain.exceptions import (
    BankLimitExceededError,
    InsufficientBalanceError,
    InvalidOrderStateError,
    InvalidPayloadError,
    OrderAmountOutOfTierLimitsError,
    OrderNotFoundError,
    ResourceNotFoundError,
    TooManyCancellationsError,
    TraderOfflineError,
)
from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from p2p_domain.pdf_receipt import (
    ReceiptVerificationResult,
    compute_receipt_content_hash,
    verify_pdf_receipt,
)
from p2p_domain.state_machine import assert_transition_allowed
from sqlalchemy import func, select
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
    TraderCancellation,
)
from p2p_api.db.redis import redis_distributed_lock
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    lock_trader_escrow,
    post_transaction,
    release_trader_escrow,
    settle_paid_order,
    settle_paid_user_order,
)
from p2p_api.services.notifications import notify_trader_order_status
from p2p_api.services.storage import S3ReceiptStorage

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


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


async def upload_and_record_dispute_receipt(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    pdf_bytes: bytes,
    mime_type: str,
) -> tuple[Receipt, str]:
    """Upload PDF receipt to object storage and persist pending receipt database record."""
    storage = S3ReceiptStorage(settings)
    storage_key = await storage.upload_receipt_pdf(
        order_id=order_id,
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
    )
    receipt_url = await storage.get_presigned_receipt_url(storage_key)
    content_hash = compute_receipt_content_hash(pdf_bytes)
    receipt = Receipt(
        order_id=order_id,
        mime_type=mime_type,
        storage_key=storage_key,
        content_hash=content_hash,
        verification_status=ReceiptVerificationStatus.PENDING.value,
    )
    session.add(receipt)
    return receipt, receipt_url


async def rereserve_trader_collateral_for_dispute(
    session: AsyncSession,
    *,
    trader_id: UUID,
    order: Order,
) -> None:
    """Transfer available trader funds to frozen collateral account up to order amount."""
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


async def rereserve_user_escrow_for_dispute(
    session: AsyncSession,
    *,
    order: Order,
) -> None:
    """Transfer available user funds to frozen escrow account up to total required order amount."""
    if order.user_id is None:
        return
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

    receipt, receipt_url = await upload_and_record_dispute_receipt(
        session,
        settings=settings,
        order_id=order.id,
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
    )

    await rereserve_trader_collateral_for_dispute(
        session,
        trader_id=trader_id,
        order=order,
    )

    await rereserve_user_escrow_for_dispute(
        session,
        order=order,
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
            attachment_storage_key=receipt.storage_key,
        )
        session.add(msg)

    await record_audit_log(
        session,
        actor_type="trader",
        actor_id=str(trader_id),
        action="order.dispute_opened",
        order_id=order.id,
        trader_id=trader_id,
        payload={"reason": reason, "receipt_storage_key": receipt.storage_key},
    )

    trader_row = (
        await session.execute(
            select(Trader).where(Trader.id == trader_id).with_for_update()
        )
    ).scalar_one_or_none()
    if trader_row is not None:
        active_disputes = (
            await session.execute(
                select(func.count(Dispute.id))
                .join(Order, Dispute.order_id == Order.id)
                .where(
                    Order.trader_id == trader_id,
                    Dispute.verdict.is_(None),
                )
            )
        ).scalar_one()
        if active_disputes >= 3:
            trader_row.is_online = False
            logger.warning(
                "Trader %s automatically suspended from shift due to %d active open disputes",
                trader_id,
                active_disputes,
            )

    await session.commit()
    await session.refresh(dispute)
    await session.refresh(order)
    return dispute, order, receipt_url


async def accept_order_by_trader(
    session: AsyncSession,
    *,
    redis_client: Redis | None,
    settings: Settings,
    order_id: UUID,
    trader: Trader,
    now: datetime | None = None,
) -> Order:
    """Trader accepts a created order, locking USDT from Available -> Frozen."""
    current_time = now or datetime.now(UTC)

    async def _execute() -> Order:
        order = (
            await session.execute(
                select(Order).where(Order.id == order_id).with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise OrderNotFoundError()

        assert_transition_allowed(OrderStatus(order.status), OrderStatus.PROCESSING)
        if _as_utc(order.expires_at) <= current_time:
            raise InvalidOrderStateError("Order TTL has already expired")
        if (
            order.amount_rub < settings.starter_min_order_rub
            or order.amount_rub > settings.starter_max_order_rub
        ):
            raise OrderAmountOutOfTierLimitsError()

        trader_row = (
            await session.execute(
                select(Trader).where(Trader.id == trader.id).with_for_update()
            )
        ).scalar_one()
        if trader_row.is_banned:
            raise InvalidOrderStateError("Banned trader cannot accept orders")
        if not trader_row.is_online:
            raise TraderOfflineError()

        active_disputes = (
            await session.execute(
                select(func.count(Dispute.id))
                .join(Order, Dispute.order_id == Order.id)
                .where(
                    Order.trader_id == trader_row.id,
                    Dispute.verdict.is_(None),
                )
            )
        ).scalar_one()
        if active_disputes >= 3:
            trader_row.is_online = False
            raise InvalidOrderStateError(
                "Trader automatically suspended from receiving orders due to excessive active disputes (limit: 3)"
            )

        bank_account = (
            await session.execute(
                select(TraderBankAccount)
                .where(
                    TraderBankAccount.trader_id == trader_row.id,
                    TraderBankAccount.is_active.is_(True),
                )
                .order_by(TraderBankAccount.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if bank_account is None:
            raise BankLimitExceededError("No active bank profile configured")
        if bank_account.daily_reset_at.date() < current_time.date():
            bank_account.daily_used_rub = Decimal("0.00")
            bank_account.daily_reset_at = current_time
        if (
            quantize_rub(bank_account.daily_used_rub + order.amount_rub)
            > bank_account.daily_limit_rub
        ):
            raise BankLimitExceededError("Active bank profile daily RUB limit exceeded")

        await lock_trader_escrow(
            session,
            trader_id=trader_row.id,
            order_id=order.id,
            amount_usdt=order.amount_usdt,
            idempotency_key=f"order:{order.id}:accept:{trader_row.id}",
        )

        bank_account.daily_used_rub = quantize_rub(
            bank_account.daily_used_rub + order.amount_rub
        )

        avail_account = await get_or_create_account(
            session,
            account_type=AccountType.TRADER_AVAILABLE,
            owner_type=OwnerType.TRADER,
            owner_id=trader_row.id,
        )
        if avail_account.balance_usdt < settings.trader_min_available_usdt:
            trader_row.is_online = False

        order.trader_id = trader_row.id
        order.accepted_at = current_time
        order.status = OrderStatus.PROCESSING.value
        order.trader_spread_usdt = quantize_usdt(
            order.amount_usdt * trader_row.spread_rate
        )
        await record_audit_log(
            session,
            actor_type=OwnerType.TRADER.value,
            actor_id=str(trader_row.id),
            action="order.accepted",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=trader_row.id,
            payload={"amount_usdt": str(order.amount_usdt)},
        )
        await session.commit()
        await session.refresh(order)
        await notify_trader_order_status(
            session,
            settings=settings,
            trader_id=trader_row.id,
            order_id=order.id,
            status_text="Заказ успешно принят вами в работу",
        )
        return order

    if redis_client is not None:
        async with redis_distributed_lock(
            redis_client,
            f"order:lock:{order_id}",
            ttl_ms=settings.redis_lock_ttl_ms,
        ) as acquired:
            if not acquired:
                raise InvalidOrderStateError(
                    "Order is currently locked by another worker"
                )
            return await _execute()

    return await _execute()


async def mark_awaiting_receipt(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    trader_id: UUID,
    now: datetime | None = None,
) -> Order:
    """Trader presses 'I paid (Awaiting receipt)', blocking re-route for 3-5 minutes."""
    current_time = now or datetime.now(UTC)
    order = (
        await session.execute(
            select(Order)
            .where(Order.id == order_id, Order.trader_id == trader_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()

    assert_transition_allowed(OrderStatus(order.status), OrderStatus.AWAITING_RECEIPT)
    if _as_utc(order.expires_at) <= current_time:
        raise InvalidOrderStateError("Order TTL has already expired")

    buffer_until = current_time + timedelta(
        seconds=settings.awaiting_receipt_buffer_seconds
    )
    order.status = OrderStatus.AWAITING_RECEIPT.value
    order.receipt_buffer_until = buffer_until
    trader_row = (
        await session.execute(
            select(Trader).where(Trader.id == trader_id).with_for_update()
        )
    ).scalar_one_or_none()
    if trader_row is not None:
        trader_row.consecutive_skips = 0
    await record_audit_log(
        session,
        actor_type=OwnerType.TRADER.value,
        actor_id=str(trader_id),
        action="order.awaiting_receipt",
        order_id=order.id,
        merchant_id=order.merchant_id,
        trader_id=trader_id,
        payload={"receipt_buffer_until": buffer_until.isoformat()},
    )
    await session.commit()
    await session.refresh(order)
    await notify_trader_order_status(
        session,
        settings=settings,
        trader_id=trader_id,
        order_id=order.id,
        status_text="Ожидание загрузки чека зафиксировано",
    )
    return order


async def submit_receipt_pdf(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    trader_id: UUID,
    pdf_bytes: bytes,
    mime_type: str,
    storage_key: str | None = None,
    now: datetime | None = None,
    redis_client: Redis | None = None,
) -> tuple[Order, Receipt]:
    """Verify PDF receipt; settle order to paid or move to on_hold on verification failure."""
    current_time = now or datetime.now(UTC)
    order = (
        await session.execute(
            select(Order)
            .where(Order.id == order_id, Order.trader_id == trader_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()

    current_status = OrderStatus(order.status)
    if current_status not in (OrderStatus.PROCESSING, OrderStatus.AWAITING_RECEIPT):
        raise InvalidOrderStateError(
            f"Cannot upload receipt in state {current_status.value}"
        )
    if order.accepted_at is None:
        raise InvalidOrderStateError("Order has no accepted_at timestamp")

    verification = verify_pdf_receipt(
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
        expected_amount_rub=order.amount_rub,
        order_accepted_at=order.accepted_at,
        order_expires_at=order.expires_at,
    )

    content_hash = verification.content_hash
    if content_hash and verification.verified:
        dup_stmt = (
            select(Receipt.id)
            .where(
                Receipt.content_hash == content_hash,
                Receipt.order_id != order.id,
                Receipt.verification_status == ReceiptVerificationStatus.VERIFIED.value,
            )
            .limit(1)
        )
        has_dup = (await session.execute(dup_stmt)).scalar_one_or_none()
        if has_dup is not None:
            verification = ReceiptVerificationResult(
                verified=False,
                pdf_producer=verification.pdf_producer,
                pdf_creator=verification.pdf_creator,
                parsed_amount_rub=verification.parsed_amount_rub,
                parsed_paid_at=verification.parsed_paid_at,
                content_hash=content_hash,
                raw_sha256=verification.raw_sha256,
                operation_id=verification.operation_id,
                failure_reason="Duplicate receipt detected: this payment receipt was already submitted and verified for another order",
            )

    resolved_storage_key = storage_key or await S3ReceiptStorage(
        settings
    ).upload_receipt_pdf(
        order_id=order.id,
        pdf_bytes=pdf_bytes,
        mime_type=mime_type,
    )

    receipt = Receipt(
        order_id=order.id,
        mime_type=mime_type,
        pdf_producer=verification.pdf_producer,
        pdf_creator=verification.pdf_creator,
        parsed_amount_rub=verification.parsed_amount_rub,
        parsed_paid_at=verification.parsed_paid_at,
        verification_status=(
            ReceiptVerificationStatus.VERIFIED.value
            if verification.verified
            else ReceiptVerificationStatus.FAILED.value
        ),
        failure_reason=verification.failure_reason,
        storage_key=resolved_storage_key,
        content_hash=content_hash,
    )
    session.add(receipt)

    if redis_client is not None and content_hash and verification.verified:
        await redis_client.set(
            f"receipt:hash:{content_hash}", str(order.id), ex=86400 * 30
        )

    if verification.verified:
        assert_transition_allowed(current_status, OrderStatus.PAID)
        if order.merchant_id is not None:
            merchant_payout = quantize_usdt(order.amount_usdt - order.platform_fee_usdt)
            await settle_paid_order(
                session,
                order_id=order.id,
                trader_id=trader_id,
                merchant_id=order.merchant_id,
                frozen_usdt=order.amount_usdt,
                merchant_payout_usdt=merchant_payout,
                platform_fee_usdt=order.platform_fee_usdt,
                trader_spread_usdt=order.trader_spread_usdt,
                idempotency_key=f"order:{order.id}:paid",
            )
        elif order.user_id is not None:
            await settle_paid_user_order(
                session,
                order_id=order.id,
                user_id=order.user_id,
                trader_id=trader_id,
                amount_usdt=order.amount_usdt,
                service_fee_usdt=order.platform_fee_usdt,
                trader_reward_usdt=order.trader_spread_usdt,
                trader_collateral_usdt=order.amount_usdt,
                idempotency_key=f"order:{order.id}:paid",
            )
        order.status = OrderStatus.PAID.value
        trader_row = (
            await session.execute(
                select(Trader).where(Trader.id == trader_id).with_for_update()
            )
        ).scalar_one_or_none()
        if trader_row is not None:
            trader_row.consecutive_skips = 0
        action = "order.paid"
    else:
        assert_transition_allowed(current_status, OrderStatus.ON_HOLD)
        order.status = OrderStatus.ON_HOLD.value
        order.on_hold_until = current_time + timedelta(
            seconds=settings.on_hold_timeout_seconds
        )
        action = "order.on_hold"

    await record_audit_log(
        session,
        actor_type=OwnerType.TRADER.value,
        actor_id=str(trader_id),
        action=action,
        order_id=order.id,
        merchant_id=order.merchant_id,
        trader_id=trader_id,
        payload={
            "verified": verification.verified,
            "failure_reason": verification.failure_reason,
        },
    )
    await session.commit()
    await session.refresh(order)
    await session.refresh(receipt)
    await notify_trader_order_status(
        session,
        settings=settings,
        trader_id=trader_id,
        order_id=order.id,
        status_text=f"Чек обработан, статус ордера: {order.status}",
    )
    return order, receipt


async def reroute_or_expire_processing_order(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    actor_type: str,
    trader_id: UUID | None = None,
    now: datetime | None = None,
) -> Order:
    """Release escrow and either re-route to created (TTL > 120s) or mark expired."""
    current_time = now or datetime.now(UTC)
    order = (
        await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()
    if trader_id is not None and order.trader_id != trader_id:
        raise OrderNotFoundError()

    current_status = OrderStatus(order.status)
    if current_status != OrderStatus.PROCESSING or order.trader_id is None:
        raise InvalidOrderStateError("Only processing orders can be rerouted/expired")

    assigned_trader_id = order.trader_id
    if actor_type == OwnerType.TRADER.value:
        one_hour_ago = current_time - timedelta(hours=1)
        cancel_count = (
            await session.execute(
                select(func.count(TraderCancellation.id)).where(
                    TraderCancellation.trader_id == assigned_trader_id,
                    TraderCancellation.created_at >= one_hour_ago,
                )
            )
        ).scalar_one()
        if int(cancel_count) >= settings.trader_max_cancels_per_hour:
            raise TooManyCancellationsError()
        session.add(
            TraderCancellation(
                trader_id=assigned_trader_id,
                order_id=order.id,
                created_at=current_time,
            )
        )

    remaining_order_ttl = (_as_utc(order.expires_at) - current_time).total_seconds()
    remaining_qr_ttl = (
        (_as_utc(order.qr_expires_at) - current_time).total_seconds()
        if order.qr_expires_at is not None
        else remaining_order_ttl
    )
    effective_remaining = min(remaining_order_ttl, remaining_qr_ttl)

    await release_trader_escrow(
        session,
        trader_id=assigned_trader_id,
        order_id=order.id,
        amount_usdt=order.amount_usdt,
        idempotency_key=f"order:{order.id}:release:{assigned_trader_id}:{int(current_time.timestamp())}",
    )

    bank_account = (
        await session.execute(
            select(TraderBankAccount)
            .where(
                TraderBankAccount.trader_id == assigned_trader_id,
                TraderBankAccount.is_active.is_(True),
            )
            .order_by(TraderBankAccount.created_at.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if (
        bank_account is not None
        and bank_account.daily_reset_at.date() == current_time.date()
    ):
        bank_account.daily_used_rub = max(
            Decimal("0.00"),
            quantize_rub(bank_account.daily_used_rub - order.amount_rub),
        )

    if effective_remaining > settings.qr_min_remaining_ttl_seconds:
        assert_transition_allowed(current_status, OrderStatus.CREATED)
        order.status = OrderStatus.CREATED.value
        order.trader_id = None
        order.accepted_at = None
        order.trader_spread_usdt = ZERO_USDT
        action = "order.rerouted"
    else:
        assert_transition_allowed(current_status, OrderStatus.EXPIRED)
        order.status = OrderStatus.EXPIRED.value
        action = "order.expired"
        if order.user_id is not None:
            total_held = order.amount_usdt + order.platform_fee_usdt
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
            await post_transaction(
                session,
                lines=[
                    LedgerLine(user_frozen.id, LedgerDirection.DEBIT, total_held),
                    LedgerLine(user_avail.id, LedgerDirection.CREDIT, total_held),
                ],
                reference_type=LedgerReferenceType.ORDER,
                reference_id=order.id,
                idempotency_key=f"order:{order.id}:expire:user_unfreeze",
            )

    if actor_type == OwnerType.SYSTEM.value:
        trader_row = (
            await session.execute(
                select(Trader).where(Trader.id == assigned_trader_id).with_for_update()
            )
        ).scalar_one()
        trader_row.consecutive_skips += 1
        if trader_row.consecutive_skips >= settings.trader_consecutive_skips_limit:
            trader_row.is_online = False

    await record_audit_log(
        session,
        actor_type=actor_type,
        actor_id=(
            str(assigned_trader_id) if actor_type == OwnerType.TRADER.value else None
        ),
        action=action,
        order_id=order.id,
        merchant_id=order.merchant_id,
        trader_id=assigned_trader_id,
        payload={"effective_remaining_seconds": int(effective_remaining)},
    )
    await session.commit()
    await session.refresh(order)
    if assigned_trader_id is not None:
        await notify_trader_order_status(
            session,
            settings=settings,
            trader_id=assigned_trader_id,
            order_id=order.id,
            status_text=f"Заказ снят, статус: {order.status}",
        )
    return order
