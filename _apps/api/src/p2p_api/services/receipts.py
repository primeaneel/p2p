"""Receipt uploading, parsing, verification, and payment settlement."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from p2p_domain.enums import (
    OrderStatus,
    OwnerType,
    ReceiptVerificationStatus,
)
from p2p_domain.exceptions import (
    InvalidOrderStateError,
    OrderNotFoundError,
)
from p2p_domain.finance import quantize_usdt
from p2p_domain.pdf_receipt import (
    ReceiptVerificationResult,
    compute_receipt_content_hash,
    verify_pdf_receipt,
)
from p2p_domain.state_machine import assert_transition_allowed
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Order,
    Receipt,
    Trader,
)
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    settle_paid_order,
    settle_paid_user_order,
)
from p2p_api.services.notifications import notify_trader_order_status
from p2p_api.services.storage import S3ReceiptStorage

if TYPE_CHECKING:
    from redis.asyncio import Redis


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
    verify_receipt_fn: Callable[..., ReceiptVerificationResult] | None = None,
    notify_trader_fn: Callable[..., Any] | None = None,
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

    verify_fn = verify_receipt_fn or verify_pdf_receipt
    verification = verify_fn(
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

    notify_fn = notify_trader_fn or notify_trader_order_status
    await notify_fn(
        session,
        settings=settings,
        trader_id=trader_id,
        order_id=order.id,
        status_text=f"Чек обработан, статус ордера: {order.status}",
    )
    return order, receipt
