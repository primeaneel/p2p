"""Order lifecycle service enforcing state machine, locks, idempotency, and ledger rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from p2p_domain.exceptions import (
    IdempotencyConflictError,
    MaintenanceModeError,
    OrderNotFoundError,
    QrDuplicateError,
)
from p2p_domain.finance import (
    ZERO_USDT,
    calculate_order_amounts,
    quantize_rub,
)
from p2p_domain.qr import parse_and_validate_qr
from p2p_observability.logging import bind_log_context
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Receipt,
    ReceiptVerificationStatus,
)
from p2p_api.db.redis import is_maintenance_mode
from p2p_api.services.audit import record_audit_log
from p2p_api.services.disputes import (
    add_dispute_message,
    list_dispute_messages,
    open_merchant_dispute,
    resolve_dispute,
)
from p2p_api.services.notifications import (
    notify_online_traders_pool_order,
)
from p2p_api.services.rate_provider import RateProvider
from p2p_api.services.storage import S3ReceiptStorage
from p2p_api.services.trader import (
    accept_order_by_trader,
    mark_awaiting_receipt,
    reroute_or_expire_processing_order,
    submit_receipt_pdf,
)
from p2p_api.tasks.webhooks import enqueue_order_webhook

__all__ = [
    "accept_order_by_trader",
    "add_dispute_message",
    "create_order",
    "dispatch_order_status_webhook",
    "get_merchant_order",
    "list_dispute_messages",
    "mark_awaiting_receipt",
    "open_merchant_dispute",
    "reroute_or_expire_processing_order",
    "resolve_dispute",
    "submit_receipt_pdf",
]


def _as_utc(dt: datetime) -> datetime:
    """Normalize DB datetimes to timezone-aware UTC (handles SQLite naive values)."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def create_order(
    session: AsyncSession,
    *,
    redis_client: Redis | None,
    settings: Settings,
    merchant: Merchant,
    merchant_order_id: str,
    amount_rub: Decimal,
    qr_payload: str,
    webhook_url: str,
    now: datetime | None = None,
) -> tuple[Order, bool]:
    """Create a new order or return an existing order on idempotent replay.

    Returns (order, created_flag) where created_flag=True -> 201 Created, False -> 200 OK.
    """
    current_time = now or datetime.now(UTC)

    if redis_client is not None and await is_maintenance_mode(redis_client):
        raise MaintenanceModeError()

    normalized_amount_rub = quantize_rub(amount_rub)

    existing_stmt = select(Order).where(
        Order.merchant_id == merchant.id,
        Order.merchant_order_id == merchant_order_id,
    )
    existing_order = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing_order is not None:
        same_amount = existing_order.amount_rub == normalized_amount_rub
        same_webhook = existing_order.webhook_url == webhook_url
        same_qr_raw = existing_order.qr_payload == qr_payload.strip()
        if not (same_amount and same_webhook and same_qr_raw):
            try:
                parsed_retry = parse_and_validate_qr(
                    qr_payload,
                    expected_amount_rub=normalized_amount_rub,
                    min_remaining_ttl_seconds=0,
                    now=current_time,
                )
                same_qr_hash = parsed_retry.qr_hash == existing_order.qr_hash
            except Exception:
                same_qr_hash = False
            if not (same_amount and same_webhook and (same_qr_raw or same_qr_hash)):
                raise IdempotencyConflictError()

        bind_log_context(
            order_id=str(existing_order.id),
            merchant_id=str(merchant.id),
        )
        return existing_order, False

    parsed_qr = parse_and_validate_qr(
        qr_payload,
        expected_amount_rub=normalized_amount_rub,
        min_remaining_ttl_seconds=settings.qr_min_remaining_ttl_seconds,
        now=current_time,
    )

    duplicate_qr = (
        await session.execute(
            select(Order.id).where(Order.qr_hash == parsed_qr.qr_hash)
        )
    ).scalar_one_or_none()
    if duplicate_qr is not None:
        raise QrDuplicateError()

    rate_provider = RateProvider(settings=settings, redis_client=redis_client)
    exchange_rate = await rate_provider.get_usdt_rub_rate()

    financials = calculate_order_amounts(
        amount_rub=normalized_amount_rub,
        exchange_rate=exchange_rate,
        platform_spread=settings.default_platform_spread,
        merchant_fee_rate=merchant.fee_rate,
    )

    expires_at = current_time + timedelta(seconds=settings.order_ttl_seconds)
    order = Order(
        merchant_id=merchant.id,
        merchant_order_id=merchant_order_id,
        status=OrderStatus.CREATED.value,
        amount_rub=financials.amount_rub,
        rate_locked=financials.rate_locked,
        amount_usdt=financials.amount_usdt,
        platform_fee_usdt=financials.platform_fee_usdt,
        trader_spread_usdt=ZERO_USDT,
        qr_payload=parsed_qr.normalized_payload,
        qr_hash=parsed_qr.qr_hash,
        qr_expires_at=parsed_qr.qr_expires_at,
        webhook_url=webhook_url,
        expires_at=expires_at,
    )
    session.add(order)
    await session.flush()

    bind_log_context(order_id=str(order.id), merchant_id=str(merchant.id))
    await record_audit_log(
        session,
        actor_type=OwnerType.MERCHANT.value,
        actor_id=str(merchant.id),
        action="order.created",
        order_id=order.id,
        merchant_id=merchant.id,
        payload={
            "merchant_order_id": merchant_order_id,
            "amount_rub": str(order.amount_rub),
            "amount_usdt": str(order.amount_usdt),
            "rate_locked": str(order.rate_locked),
        },
    )
    await session.commit()
    await session.refresh(order)
    await notify_online_traders_pool_order(session, settings=settings, order=order)
    return order, True


async def get_merchant_order(
    session: AsyncSession,
    *,
    settings: Settings,
    merchant: Merchant,
    order_id: UUID,
) -> tuple[Order, str | None]:
    """Fetch merchant-owned order and signed receipt URL if paid."""
    stmt = select(Order).where(Order.id == order_id, Order.merchant_id == merchant.id)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()

    bind_log_context(order_id=str(order.id), merchant_id=str(merchant.id))
    receipt_url: str | None = None
    if order.status == OrderStatus.PAID.value:
        receipt_stmt = (
            select(Receipt.storage_key)
            .where(
                Receipt.order_id == order.id,
                Receipt.verification_status == ReceiptVerificationStatus.VERIFIED.value,
            )
            .order_by(Receipt.created_at.desc())
            .limit(1)
        )
        storage_key = (await session.execute(receipt_stmt)).scalar_one_or_none()
        if storage_key is not None:
            receipt_url = await S3ReceiptStorage(settings).get_presigned_receipt_url(
                storage_key
            )

    return order, receipt_url


async def dispatch_order_status_webhook(
    session: AsyncSession,
    *,
    settings: Settings,
    order: Order,
) -> None:
    """Load merchant and enqueue canonical HMAC-signed status webhook for an order."""
    merchant = (
        await session.execute(select(Merchant).where(Merchant.id == order.merchant_id))
    ).scalar_one_or_none()
    if merchant is None:
        return

    receipt_url: str | None = None
    if order.status == OrderStatus.PAID.value:
        storage_key = (
            await session.execute(
                select(Receipt.storage_key)
                .where(
                    Receipt.order_id == order.id,
                    Receipt.verification_status
                    == ReceiptVerificationStatus.VERIFIED.value,
                )
                .order_by(Receipt.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if storage_key is not None:
            receipt_url = await S3ReceiptStorage(settings).get_presigned_receipt_url(
                storage_key
            )

    if order.webhook_url:
        enqueue_order_webhook(
            webhook_url=order.webhook_url,
            merchant_id=str(merchant.id),
            merchant_secret=merchant.api_secret,
            order_id=str(order.id),
            merchant_order_id=order.merchant_order_id or "",
            status=order.status,
            amount_rub=f"{order.amount_rub:.2f}",
            amount_usdt=f"{order.amount_usdt:.6f}",
            rate_locked=f"{order.rate_locked:.6f}",
            receipt_url=receipt_url,
        )
