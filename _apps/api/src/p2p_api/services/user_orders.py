"""User Orders service: QR parsing, quote estimation, creation with hold, and disputes ([MVP] §3)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from p2p_domain.enums import (
    AccountType,
    LedgerDirection,
    LedgerReferenceType,
    OrderStatus,
    OwnerType,
)
from p2p_domain.exceptions import (
    InsufficientFundsError,
    InvalidPayloadError,
    InvalidStateTransitionError,
    MaintenanceModeError,
    NotFoundError,
    OrderAmountOutOfTierLimitsError,
    QrDuplicateError,
)
from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from p2p_domain.qr import parse_and_validate_qr
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import Dispute, DisputeMessage, Order, Receipt, User
from p2p_api.db.redis import is_maintenance_mode
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    post_transaction,
)
from p2p_api.services.rate_provider import RateProvider
from p2p_api.services.storage import S3ReceiptStorage

DEFAULT_SERVICE_FEE_RATE = Decimal("0.015000")


def compute_qr_hash(payload: str) -> str:
    """Return deterministic SHA-256 hex digest of a trimmed QR payload."""
    return hashlib.sha256(payload.strip().encode("utf-8")).hexdigest()


async def assert_qr_hash_not_active(session: AsyncSession, qr_hash: str) -> None:
    """Verify that the QR code payload is not currently present in an active order."""
    active_statuses = (
        OrderStatus.CREATED.value,
        OrderStatus.PROCESSING.value,
        OrderStatus.AWAITING_RECEIPT.value,
        OrderStatus.ON_HOLD.value,
    )
    dup_stmt = select(Order).where(
        Order.qr_hash == qr_hash,
        Order.status.in_(active_statuses),
    )
    duplicate = (await session.execute(dup_stmt)).scalar_one_or_none()
    if duplicate is not None:
        raise QrDuplicateError("QR code is already active or in process")


async def hold_user_order_escrow(
    session: AsyncSession,
    *,
    user_id: UUID,
    total_usdt: Decimal,
    order_id: UUID,
    idempotency_key: str,
) -> None:
    """Execute double-entry ledger lock transferring total USDT from user available to frozen account."""
    user_avail = await get_or_create_account(
        session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    if user_avail.balance_usdt < total_usdt:
        raise InsufficientFundsError(
            f"Insufficient available balance: {user_avail.balance_usdt:.6f} < required {total_usdt:.6f} USDT"
        )

    user_frozen = await get_or_create_account(
        session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )

    lines = [
        LedgerLine(
            account_id=user_avail.id,
            direction=LedgerDirection.DEBIT,
            amount_usdt=total_usdt,
        ),
        LedgerLine(
            account_id=user_frozen.id,
            direction=LedgerDirection.CREDIT,
            amount_usdt=total_usdt,
        ),
    ]
    await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.ORDER,
        reference_id=order_id,
        idempotency_key=f"user_escrow:{idempotency_key}",
    )


async def unfreeze_user_order_escrow(
    session: AsyncSession,
    *,
    user_id: UUID,
    total_held: Decimal,
    order_id: UUID,
) -> None:
    """Release frozen user funds back to available balance upon order cancellation."""
    user_avail = await get_or_create_account(
        session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    user_frozen = await get_or_create_account(
        session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user_id,
    )
    lines = [
        LedgerLine(
            account_id=user_frozen.id,
            direction=LedgerDirection.DEBIT,
            amount_usdt=total_held,
        ),
        LedgerLine(
            account_id=user_avail.id,
            direction=LedgerDirection.CREDIT,
            amount_usdt=total_held,
        ),
    ]
    await post_transaction(
        session,
        lines=lines,
        reference_type=LedgerReferenceType.ORDER,
        reference_id=order_id,
        idempotency_key=f"order_cancel_refund:{order_id}",
    )


async def estimate_user_order(
    amount_rub: Decimal,
    *,
    rate_provider: RateProvider,
    service_fee_rate: Decimal = DEFAULT_SERVICE_FEE_RATE,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Compute rate, order USDT, fee USDT, and total USDT required from user."""
    rub = quantize_rub(amount_rub)
    if rub <= Decimal("0.00"):
        raise InvalidPayloadError("amount_rub must be greater than zero")

    rate = await rate_provider.get_usdt_rub_rate()
    order_usdt = quantize_usdt(rub / rate)
    fee_usdt = quantize_usdt(order_usdt * service_fee_rate)
    total_usdt = order_usdt + fee_usdt
    return rate, order_usdt, fee_usdt, total_usdt


async def create_user_order(
    session: AsyncSession,
    *,
    user: User,
    qr_payload: str,
    amount_rub: Decimal,
    rate_provider: RateProvider,
    settings: Settings,
    idempotency_key: str,
    redis_client: Redis | None = None,
    ttl_minutes: int = 15,
) -> Order:
    """Create a new user order, verify QR uniqueness, and freeze user funds in escrow."""
    if redis_client is not None and await is_maintenance_mode(redis_client):
        raise MaintenanceModeError()

    normalized_amount_rub = quantize_rub(amount_rub)
    if (
        normalized_amount_rub < settings.starter_min_order_rub
        or normalized_amount_rub > settings.starter_max_order_rub
    ):
        raise OrderAmountOutOfTierLimitsError()

    parsed = parse_and_validate_qr(
        qr_payload, expected_amount_rub=normalized_amount_rub
    )
    clean_payload = parsed.normalized_payload
    qr_hash = parsed.qr_hash

    await assert_qr_hash_not_active(session, qr_hash)

    rate, order_usdt, fee_usdt, total_usdt = await estimate_user_order(
        amount_rub, rate_provider=rate_provider
    )

    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl_minutes)
    order_id = uuid4()

    await hold_user_order_escrow(
        session,
        user_id=user.id,
        total_usdt=total_usdt,
        order_id=order_id,
        idempotency_key=idempotency_key,
    )

    order = Order(
        id=order_id,
        user_id=user.id,
        status=OrderStatus.CREATED.value,
        amount_rub=quantize_rub(amount_rub),
        rate_locked=rate,
        amount_usdt=order_usdt,
        platform_fee_usdt=fee_usdt,
        trader_spread_usdt=ZERO_USDT,
        qr_payload=clean_payload,
        qr_hash=qr_hash,
        qr_expires_at=parsed.qr_expires_at,
        expires_at=expires_at,
    )
    session.add(order)
    await session.commit()
    await session.refresh(order)
    return order


async def get_user_order(
    session: AsyncSession,
    *,
    user_id: UUID,
    order_id: UUID,
    settings: Settings,
) -> tuple[Order, str | None]:
    """Fetch order details owned by user and generate receipt URL if paid."""
    stmt = select(Order).where(Order.id == order_id, Order.user_id == user_id)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError(f"Order {order_id} not found")

    receipt_url: str | None = None
    if order.status == OrderStatus.PAID.value:
        rec_stmt = (
            select(Receipt)
            .where(Receipt.order_id == order.id)
            .order_by(Receipt.created_at.desc())
        )
        receipt = (await session.execute(rec_stmt)).scalars().first()
        if receipt is not None:
            storage = S3ReceiptStorage(settings)
            receipt_url = await storage.get_presigned_receipt_url(receipt.storage_key)

    return order, receipt_url


async def cancel_user_order(
    session: AsyncSession,
    *,
    user_id: UUID,
    order_id: UUID,
) -> Order:
    """Cancel order if still in created/pending state and unfreeze user funds."""
    stmt = (
        select(Order)
        .where(Order.id == order_id, Order.user_id == user_id)
        .with_for_update()
    )
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError(f"Order {order_id} not found")

    if order.status != OrderStatus.CREATED.value:
        raise InvalidStateTransitionError(
            f"Cannot cancel order in status '{order.status}'; cancellation is only permitted before trader assignment"
        )

    order.status = OrderStatus.CANCELED.value

    total_held = order.amount_usdt + order.platform_fee_usdt
    await unfreeze_user_order_escrow(
        session,
        user_id=user_id,
        total_held=total_held,
        order_id=order.id,
    )

    await session.commit()
    await session.refresh(order)
    return order


async def open_user_dispute(
    session: AsyncSession,
    *,
    user_id: UUID,
    order_id: UUID,
    reason: str,
) -> tuple[Dispute, Order]:
    """Open dispute by user on an order in progress or paid."""
    stmt = (
        select(Order)
        .where(Order.id == order_id, Order.user_id == user_id)
        .with_for_update()
    )
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError(f"Order {order_id} not found")

    allowed_dispute_statuses = (
        OrderStatus.PROCESSING.value,
        OrderStatus.AWAITING_RECEIPT.value,
        OrderStatus.PAID.value,
    )
    if order.status not in allowed_dispute_statuses:
        raise InvalidStateTransitionError(
            f"Cannot open dispute on order in status '{order.status}'"
        )

    order.status = OrderStatus.DISPUTE.value
    dispute = Dispute(
        order_id=order.id,
        opened_by="user",
        reason=reason.strip(),
        verdict=None,
    )
    session.add(dispute)
    await session.commit()
    await session.refresh(dispute)
    return dispute, order


async def list_user_orders(
    session: AsyncSession,
    *,
    user_id: UUID,
    status_filter: OrderStatus | None = None,
    limit: int = 50,
) -> list[Order]:
    """List orders belonging to the user with optional status filter."""
    stmt = select(Order).where(Order.user_id == user_id)
    if status_filter is not None:
        stmt = stmt.where(Order.status == status_filter.value)
    stmt = stmt.order_by(Order.created_at.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_order_dispute(
    session: AsyncSession,
    *,
    order_id: UUID,
) -> Dispute:
    """Get active dispute for an order."""
    stmt = select(Dispute).where(Dispute.order_id == order_id)
    dispute = (await session.execute(stmt)).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError(f"Dispute for order {order_id} not found")
    return dispute


async def add_dispute_message(
    session: AsyncSession,
    *,
    dispute_id: UUID,
    sender_type: str,
    sender_id: str | None,
    message: str,
    attachment_storage_key: str | None = None,
) -> DisputeMessage:
    """Append a message to an active dispute thread."""
    stmt = select(Dispute).where(Dispute.id == dispute_id)
    dispute = (await session.execute(stmt)).scalar_one_or_none()
    if dispute is None:
        raise NotFoundError(f"Dispute {dispute_id} not found")

    msg = DisputeMessage(
        dispute_id=dispute.id,
        sender_type=sender_type,
        sender_id=sender_id,
        message=message.strip(),
        attachment_storage_key=attachment_storage_key,
    )
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    return msg


async def list_dispute_messages(
    session: AsyncSession,
    *,
    dispute_id: UUID,
) -> list[DisputeMessage]:
    """List messages in a dispute thread ordered chronologically."""
    stmt = (
        select(DisputeMessage)
        .where(DisputeMessage.dispute_id == dispute_id)
        .order_by(DisputeMessage.created_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())
