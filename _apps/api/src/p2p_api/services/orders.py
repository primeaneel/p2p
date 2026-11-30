"""Order lifecycle service enforcing state machine, locks, idempotency, and ledger rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from p2p_domain.exceptions import (
    BankLimitExceededError,
    IdempotencyConflictError,
    InvalidOrderStateError,
    MaintenanceModeError,
    OrderAmountOutOfTierLimitsError,
    OrderNotFoundError,
    QrDuplicateError,
    TooManyCancellationsError,
    TraderOfflineError,
)
from p2p_domain.finance import (
    ZERO_USDT,
    calculate_order_amounts,
    quantize_rub,
    quantize_usdt,
    recalculate_expired_paid,
)
from p2p_domain.pdf_receipt import verify_pdf_receipt
from p2p_domain.qr import parse_and_validate_qr
from p2p_domain.state_machine import assert_transition_allowed
from p2p_observability.logging import bind_log_context
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import (
    AccountType,
    Dispute,
    DisputeMessage,
    DisputeVerdict,
    LedgerDirection,
    LedgerEntry,
    LedgerReferenceType,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Receipt,
    ReceiptVerificationStatus,
    Trader,
    TraderBankAccount,
    TraderCancellation,
)
from p2p_api.db.redis import is_maintenance_mode, redis_distributed_lock
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    lock_trader_escrow,
    post_transaction,
    re_reserve_from_available_or_insurance,
    release_trader_escrow,
    settle_paid_order,
    settle_paid_user_order,
)
from p2p_api.services.notifications import (
    notify_online_traders_pool_order,
    notify_trader_order_status,
)
from p2p_api.services.rate_provider import RateProvider
from p2p_api.services.storage import S3ReceiptStorage
from p2p_api.tasks.webhooks import enqueue_order_webhook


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


async def open_merchant_dispute(
    session: AsyncSession,
    *,
    merchant: Merchant,
    order_id: UUID,
    reason: str,
    evidence_url: str | None,
    comment: str | None,
    settings: Settings | None = None,
) -> tuple[Dispute, Order, bool]:
    """Open or idempotently fetch a merchant dispute on a paid or expired order."""
    stmt = (
        select(Order)
        .where(Order.id == order_id, Order.merchant_id == merchant.id)
        .with_for_update()
    )
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()

    bind_log_context(
        order_id=str(order.id),
        merchant_id=str(merchant.id),
        trader_id=str(order.trader_id) if order.trader_id else None,
    )

    existing_dispute = (
        await session.execute(select(Dispute).where(Dispute.order_id == order.id))
    ).scalar_one_or_none()
    if existing_dispute is not None:
        same_payload = (
            existing_dispute.reason == reason
            and existing_dispute.evidence_url == evidence_url
            and existing_dispute.comment == comment
        )
        if not same_payload:
            raise IdempotencyConflictError(
                "Dispute already opened for this order with different details"
            )
        return existing_dispute, order, False

    current_status = OrderStatus(order.status)
    assert_transition_allowed(current_status, OrderStatus.DISPUTE)

    if current_status == OrderStatus.EXPIRED:
        if order.trader_id is None:
            raise InvalidOrderStateError(
                "Cannot open dispute on expired order without an assigned trader"
            )
        await re_reserve_from_available_or_insurance(
            session,
            trader_id=order.trader_id,
            order_id=order.id,
            amount_usdt=order.amount_usdt,
            idempotency_key=f"order:{order.id}:dispute_re_reserve",
        )

    order.status = OrderStatus.DISPUTE.value
    dispute = Dispute(
        order_id=order.id,
        opened_by=OwnerType.MERCHANT.value,
        reason=reason,
        evidence_url=evidence_url,
        comment=comment,
    )
    session.add(dispute)
    await session.flush()

    await record_audit_log(
        session,
        actor_type=OwnerType.MERCHANT.value,
        actor_id=str(merchant.id),
        action="order.dispute_opened",
        order_id=order.id,
        merchant_id=merchant.id,
        trader_id=order.trader_id,
        payload={"reason": reason, "previous_status": current_status.value},
    )
    await session.commit()
    await session.refresh(dispute)
    await session.refresh(order)
    if order.trader_id is not None:
        from p2p_api.core.config import get_settings

        resolved_settings = settings or get_settings()
        await notify_trader_order_status(
            session,
            settings=resolved_settings,
            trader_id=order.trader_id,
            order_id=order.id,
            status_text=f"dispute (мерчант открыл апелляцию: {reason})",
        )
    return dispute, order, True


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
        """Execute transactional checks, escrow locking, and order status transition."""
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
    )
    session.add(receipt)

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


async def resolve_dispute(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    order_id: UUID,
    verdict: DisputeVerdict,
    actual_rate: Decimal | None = None,
    penalty_usdt: Decimal = ZERO_USDT,
    now: datetime | None = None,
) -> Order:
    """Resolve an active dispute with Resolved_Paid, Resolved_Failed, or Resolved_Penalty."""
    current_time = now or datetime.now(UTC)
    order = (
        await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
    ).scalar_one_or_none()
    dispute = None
    if order is None:
        dispute = (
            await session.execute(
                select(Dispute).where(Dispute.id == order_id).with_for_update()
            )
        ).scalar_one_or_none()
        if dispute is not None:
            order = (
                await session.execute(
                    select(Order).where(Order.id == dispute.order_id).with_for_update()
                )
            ).scalar_one_or_none()
    else:
        dispute = (
            await session.execute(
                select(Dispute).where(Dispute.order_id == order.id).with_for_update()
            )
        ).scalar_one_or_none()

    if order is None:
        raise OrderNotFoundError()
    if order.trader_id is None:
        raise InvalidOrderStateError("Disputed order must have an assigned trader")
    if dispute is None:
        raise InvalidOrderStateError("Dispute record does not exist")

    merchant = None
    if order.merchant_id is not None:
        merchant = (
            await session.execute(
                select(Merchant).where(Merchant.id == order.merchant_id)
            )
        ).scalar_one_or_none()

    trader = (
        await session.execute(
            select(Trader).where(Trader.id == order.trader_id).with_for_update()
        )
    ).scalar_one()

    existing_settlement = (
        await session.execute(
            select(LedgerEntry.id).where(
                LedgerEntry.reference_type == LedgerReferenceType.ORDER.value,
                LedgerEntry.reference_id == order.id,
                LedgerEntry.idempotency_key.like(f"order:{order.id}:paid%"),
            )
        )
    ).first()
    already_settled = existing_settlement is not None

    if order.user_id is not None:
        target_status = (
            OrderStatus.PAID
            if verdict == DisputeVerdict.RESOLVED_PAID
            else OrderStatus.CANCELED
        )
        assert_transition_allowed(OrderStatus(order.status), target_status)

        if verdict == DisputeVerdict.RESOLVED_FAILED:
            if already_settled:
                trader_avail = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_AVAILABLE,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                fee_acc = await get_or_create_account(
                    session,
                    account_type=AccountType.PLATFORM_FEE,
                    owner_type=OwnerType.PLATFORM,
                    owner_id=None,
                )
                user_avail = await get_or_create_account(
                    session,
                    account_type=AccountType.USER_AVAILABLE,
                    owner_type=OwnerType.USER,
                    owner_id=order.user_id,
                )
                trader_payout = quantize_usdt(
                    order.amount_usdt + order.trader_spread_usdt
                )
                platform_net_fee = quantize_usdt(
                    order.platform_fee_usdt - order.trader_spread_usdt
                )
                total_user_usdt = quantize_usdt(
                    order.amount_usdt + order.platform_fee_usdt
                )
                await post_transaction(
                    session,
                    lines=[
                        LedgerLine(
                            trader_avail.id, LedgerDirection.DEBIT, trader_payout
                        ),
                        LedgerLine(fee_acc.id, LedgerDirection.DEBIT, platform_net_fee),
                        LedgerLine(
                            user_avail.id, LedgerDirection.CREDIT, total_user_usdt
                        ),
                    ],
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:post_settle_reversal",
                )
            else:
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
                total_user_usdt = quantize_usdt(
                    order.amount_usdt + order.platform_fee_usdt
                )
                await post_transaction(
                    session,
                    lines=[
                        LedgerLine(
                            user_frozen.id, LedgerDirection.DEBIT, total_user_usdt
                        ),
                        LedgerLine(
                            user_avail.id, LedgerDirection.CREDIT, total_user_usdt
                        ),
                    ],
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:user_refund",
                )
                await release_trader_escrow(
                    session,
                    trader_id=trader.id,
                    order_id=order.id,
                    amount_usdt=order.amount_usdt,
                    idempotency_key=f"dispute:{dispute.id}:failed",
                    reference_type=LedgerReferenceType.DISPUTE,
                )

            bank_account = (
                await session.execute(
                    select(TraderBankAccount)
                    .where(
                        TraderBankAccount.trader_id == trader.id,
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
            order.status = OrderStatus.CANCELED.value

        elif verdict == DisputeVerdict.RESOLVED_PAID:
            if not already_settled:
                is_overdue = current_time > _as_utc(order.expires_at)
                if (
                    is_overdue
                    and actual_rate is not None
                    and actual_rate > Decimal("0")
                ):
                    effective_rate = max(order.rate_locked, actual_rate)
                    recalc_usdt = quantize_usdt(order.amount_rub / effective_rate)
                    delta_usdt = max(
                        ZERO_USDT, quantize_usdt(order.amount_usdt - recalc_usdt)
                    )
                    if delta_usdt > ZERO_USDT:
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
                                LedgerLine(
                                    user_frozen.id, LedgerDirection.DEBIT, delta_usdt
                                ),
                                LedgerLine(
                                    user_avail.id, LedgerDirection.CREDIT, delta_usdt
                                ),
                            ],
                            reference_type=LedgerReferenceType.DISPUTE,
                            reference_id=order.id,
                            idempotency_key=f"dispute:{dispute.id}:rate_delta_refund",
                        )
                        order.amount_usdt = recalc_usdt

                await settle_paid_user_order(
                    session,
                    order_id=order.id,
                    user_id=order.user_id,
                    trader_id=trader.id,
                    amount_usdt=order.amount_usdt,
                    service_fee_usdt=order.platform_fee_usdt,
                    trader_reward_usdt=order.trader_spread_usdt,
                    trader_collateral_usdt=order.amount_usdt,
                    idempotency_key=f"dispute:{dispute.id}:paid",
                )
            else:
                await release_trader_escrow(
                    session,
                    trader_id=trader.id,
                    order_id=order.id,
                    amount_usdt=order.amount_usdt,
                    idempotency_key=f"dispute:{dispute.id}:release_re_reserve",
                    reference_type=LedgerReferenceType.DISPUTE,
                )
            order.status = OrderStatus.PAID.value

        else:  # RESOLVED_PENALTY
            if already_settled:
                trader_avail = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_AVAILABLE,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                fee_acc = await get_or_create_account(
                    session,
                    account_type=AccountType.PLATFORM_FEE,
                    owner_type=OwnerType.PLATFORM,
                    owner_id=None,
                )
                user_avail = await get_or_create_account(
                    session,
                    account_type=AccountType.USER_AVAILABLE,
                    owner_type=OwnerType.USER,
                    owner_id=order.user_id,
                )
                trader_payout = quantize_usdt(
                    order.amount_usdt + order.trader_spread_usdt
                )
                platform_net_fee = quantize_usdt(
                    order.platform_fee_usdt - order.trader_spread_usdt
                )
                total_user_usdt = quantize_usdt(
                    order.amount_usdt + order.platform_fee_usdt
                )
                await post_transaction(
                    session,
                    lines=[
                        LedgerLine(
                            trader_avail.id, LedgerDirection.DEBIT, trader_payout
                        ),
                        LedgerLine(fee_acc.id, LedgerDirection.DEBIT, platform_net_fee),
                        LedgerLine(
                            user_avail.id, LedgerDirection.CREDIT, total_user_usdt
                        ),
                    ],
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:post_settle_reversal",
                )
            else:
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
                total_user_usdt = quantize_usdt(
                    order.amount_usdt + order.platform_fee_usdt
                )
                await post_transaction(
                    session,
                    lines=[
                        LedgerLine(
                            user_frozen.id, LedgerDirection.DEBIT, total_user_usdt
                        ),
                        LedgerLine(
                            user_avail.id, LedgerDirection.CREDIT, total_user_usdt
                        ),
                    ],
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:user_refund",
                )

                trader_frozen = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_FROZEN,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                fee_acc = await get_or_create_account(
                    session,
                    account_type=AccountType.PLATFORM_FEE,
                    owner_type=OwnerType.PLATFORM,
                    owner_id=None,
                )
                trader_avail = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_AVAILABLE,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                fine = (
                    min(order.amount_usdt, quantize_usdt(penalty_usdt))
                    if penalty_usdt > ZERO_USDT
                    else ZERO_USDT
                )
                remainder = quantize_usdt(order.amount_usdt - fine)
                penalty_lines: list[LedgerLine] = [
                    LedgerLine(
                        trader_frozen.id, LedgerDirection.DEBIT, order.amount_usdt
                    ),
                ]
                if fine > ZERO_USDT:
                    penalty_lines.append(
                        LedgerLine(fee_acc.id, LedgerDirection.CREDIT, fine)
                    )
                if remainder > ZERO_USDT:
                    penalty_lines.append(
                        LedgerLine(trader_avail.id, LedgerDirection.CREDIT, remainder)
                    )
                await post_transaction(
                    session,
                    lines=penalty_lines,
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:penalty_fine",
                )

            trader.is_banned = True
            trader.is_online = False
            order.status = OrderStatus.CANCELED.value

    elif merchant is not None:
        assert_transition_allowed(
            OrderStatus(order.status),
            OrderStatus.CANCELED
            if verdict == DisputeVerdict.RESOLVED_FAILED
            else OrderStatus.PAID,
        )

        if verdict == DisputeVerdict.RESOLVED_FAILED:
            if already_settled:
                raise InvalidOrderStateError(
                    "Cannot mark already settled order as failed in arbitration"
                )
            await release_trader_escrow(
                session,
                trader_id=trader.id,
                order_id=order.id,
                amount_usdt=order.amount_usdt,
                idempotency_key=f"dispute:{dispute.id}:failed",
                reference_type=LedgerReferenceType.DISPUTE,
            )
            bank_account = (
                await session.execute(
                    select(TraderBankAccount)
                    .where(
                        TraderBankAccount.trader_id == trader.id,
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
            order.status = OrderStatus.CANCELED.value
        elif verdict == DisputeVerdict.RESOLVED_PAID:
            if not already_settled:
                is_overdue = current_time > _as_utc(order.expires_at)
                if is_overdue and actual_rate is not None:
                    recalc = recalculate_expired_paid(
                        amount_rub=order.amount_rub,
                        rate_locked=order.rate_locked,
                        rate_actual=actual_rate,
                        frozen_usdt=order.amount_usdt,
                        merchant_fee_rate=merchant.fee_rate,
                        trader_spread_rate=trader.spread_rate,
                    )
                    merchant_payout = recalc.merchant_payout_usdt
                    platform_fee = recalc.platform_fee_usdt
                    trader_spread = recalc.trader_spread_usdt
                    delta = recalc.delta_usdt
                else:
                    merchant_payout = quantize_usdt(
                        order.amount_usdt - order.platform_fee_usdt
                    )
                    platform_fee = order.platform_fee_usdt
                    trader_spread = order.trader_spread_usdt
                    delta = ZERO_USDT

                await settle_paid_order(
                    session,
                    order_id=order.id,
                    trader_id=trader.id,
                    merchant_id=merchant.id,
                    frozen_usdt=order.amount_usdt,
                    merchant_payout_usdt=merchant_payout,
                    platform_fee_usdt=platform_fee,
                    trader_spread_usdt=trader_spread,
                    extra_delta_usdt=delta,
                    idempotency_key=f"dispute:{dispute.id}:paid",
                )
            order.status = OrderStatus.PAID.value
        else:
            if not already_settled:
                merchant_payout = quantize_usdt(
                    order.amount_usdt - order.platform_fee_usdt
                )
                await settle_paid_order(
                    session,
                    order_id=order.id,
                    trader_id=trader.id,
                    merchant_id=merchant.id,
                    frozen_usdt=order.amount_usdt,
                    merchant_payout_usdt=merchant_payout,
                    platform_fee_usdt=order.platform_fee_usdt,
                    trader_spread_usdt=ZERO_USDT,
                    idempotency_key=f"dispute:{dispute.id}:penalty_settle",
                )
            else:
                if order.trader_spread_usdt > ZERO_USDT:
                    trader_avail = await get_or_create_account(
                        session,
                        account_type=AccountType.TRADER_AVAILABLE,
                        owner_type=OwnerType.TRADER,
                        owner_id=trader.id,
                    )
                    fee_acc = await get_or_create_account(
                        session,
                        account_type=AccountType.PLATFORM_FEE,
                        owner_type=OwnerType.PLATFORM,
                        owner_id=None,
                    )
                    clawback = min(trader_avail.balance_usdt, order.trader_spread_usdt)
                    if clawback > ZERO_USDT:
                        await post_transaction(
                            session,
                            lines=[
                                LedgerLine(
                                    trader_avail.id, LedgerDirection.DEBIT, clawback
                                ),
                                LedgerLine(
                                    fee_acc.id, LedgerDirection.CREDIT, clawback
                                ),
                            ],
                            reference_type=LedgerReferenceType.DISPUTE,
                            reference_id=order.id,
                            idempotency_key=f"dispute:{dispute.id}:clawback_spread",
                        )
            fine = quantize_usdt(penalty_usdt)
            if fine > ZERO_USDT:
                avail = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_AVAILABLE,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                ins = await get_or_create_account(
                    session,
                    account_type=AccountType.TRADER_INSURANCE,
                    owner_type=OwnerType.TRADER,
                    owner_id=trader.id,
                )
                fee_acc = await get_or_create_account(
                    session,
                    account_type=AccountType.PLATFORM_FEE,
                    owner_type=OwnerType.PLATFORM,
                    owner_id=None,
                )
                from_avail = min(avail.balance_usdt, fine)
                from_ins = min(ins.balance_usdt, quantize_usdt(fine - from_avail))
                total_fine = quantize_usdt(from_avail + from_ins)
                if total_fine > ZERO_USDT:
                    penalty_lines: list[LedgerLine] = []
                    if from_avail > ZERO_USDT:
                        penalty_lines.append(
                            LedgerLine(avail.id, LedgerDirection.DEBIT, from_avail)
                        )
                    if from_ins > ZERO_USDT:
                        penalty_lines.append(
                            LedgerLine(ins.id, LedgerDirection.DEBIT, from_ins)
                        )
                    penalty_lines.append(
                        LedgerLine(fee_acc.id, LedgerDirection.CREDIT, total_fine)
                    )
                    await post_transaction(
                        session,
                        lines=penalty_lines,
                        reference_type=LedgerReferenceType.DISPUTE,
                        reference_id=order.id,
                        idempotency_key=f"dispute:{dispute.id}:penalty_fine",
                    )
            trader.is_banned = True
            trader.is_online = False
            order.status = OrderStatus.PAID.value

    dispute.verdict = verdict.value
    dispute.actual_rate = actual_rate
    dispute.resolved_at = current_time

    await record_audit_log(
        session,
        actor_type="admin",
        actor_id="arbiter",
        action=f"dispute.{verdict.value}",
        order_id=order.id,
        merchant_id=order.merchant_id,
        trader_id=trader.id,
        payload={"verdict": verdict.value, "actual_rate": str(actual_rate)},
    )
    await session.commit()
    await session.refresh(order)
    active_settings = settings or get_settings()
    await notify_trader_order_status(
        session,
        settings=active_settings,
        trader_id=trader.id,
        order_id=order.id,
        status_text=f"Спор разрешен вердиктом: {verdict.value}",
    )
    return order


async def add_dispute_message(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    sender_type: str,
    sender_id: str | None,
    message: str,
    attachment_bytes: bytes | None = None,
    attachment_content_type: str | None = None,
    attachment_filename: str | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
) -> DisputeMessage:
    """Append a comment and optional evidence file to an existing dispute thread."""
    order = (
        await session.execute(select(Order).where(Order.id == order_id))
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()
    if merchant_id is not None and order.merchant_id != merchant_id:
        raise OrderNotFoundError()
    if trader_id is not None and order.trader_id != trader_id:
        raise OrderNotFoundError()

    dispute = (
        await session.execute(select(Dispute).where(Dispute.order_id == order.id))
    ).scalar_one_or_none()
    if dispute is None:
        raise InvalidOrderStateError("No dispute exists for this order")

    storage_key: str | None = None
    if attachment_bytes:
        storage_key = await S3ReceiptStorage(settings).upload_dispute_attachment(
            order_id=order.id,
            content=attachment_bytes,
            content_type=attachment_content_type or "application/octet-stream",
            filename=attachment_filename or "evidence.bin",
        )

    msg = DisputeMessage(
        dispute_id=dispute.id,
        sender_type=sender_type,
        sender_id=sender_id,
        message=message,
        attachment_storage_key=storage_key,
    )
    session.add(msg)
    await record_audit_log(
        session,
        actor_type=sender_type,
        actor_id=sender_id,
        action="dispute.message_added",
        order_id=order.id,
        merchant_id=order.merchant_id,
        trader_id=order.trader_id,
        payload={"has_attachment": storage_key is not None},
    )
    await session.commit()
    await session.refresh(msg)
    return msg


async def list_dispute_messages(
    session: AsyncSession,
    *,
    order_id: UUID,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
) -> list[DisputeMessage]:
    """Fetch all messages in an active dispute thread with ownership check."""
    order = (
        await session.execute(select(Order).where(Order.id == order_id))
    ).scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError()
    if merchant_id is not None and order.merchant_id != merchant_id:
        raise OrderNotFoundError()
    if trader_id is not None and order.trader_id != trader_id:
        raise OrderNotFoundError()

    dispute = (
        await session.execute(select(Dispute).where(Dispute.order_id == order.id))
    ).scalar_one_or_none()
    if dispute is None:
        raise InvalidOrderStateError("No dispute exists for this order")

    stmt = (
        select(DisputeMessage)
        .where(DisputeMessage.dispute_id == dispute.id)
        .order_by(DisputeMessage.created_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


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
