"""Periodic Celery beat tasks enforcing order TTL, receipt buffer, and on_hold SLAs."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from p2p_domain.state_machine import assert_transition_allowed
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import get_settings
from p2p_api.db.models import (
    AccountType,
    Dispute,
    LedgerDirection,
    LedgerReferenceType,
    Order,
    OrderStatus,
    OwnerType,
)
from p2p_api.db.session import get_session_factory
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    post_transaction,
)
from p2p_api.services.notifications import notify_trader_order_status
from p2p_api.services.orders import (
    dispatch_order_status_webhook,
    reroute_or_expire_processing_order,
)
from p2p_api.tasks.celery_app import celery_app, run_async

logger = logging.getLogger(__name__)


async def _expire_unclaimed_created_orders(
    session: AsyncSession, *, now: datetime
) -> int:
    """Transition unclaimed created orders to expired status upon TTL exhaustion."""
    stmt = (
        select(Order)
        .where(
            Order.status == OrderStatus.CREATED.value,
            (Order.expires_at <= now)
            | (Order.qr_expires_at.is_not(None) & (Order.qr_expires_at <= now)),
        )
        .with_for_update(skip_locked=True)
        .limit(100)
    )
    orders = list((await session.execute(stmt)).scalars().all())
    for order in orders:
        assert_transition_allowed(OrderStatus.CREATED, OrderStatus.EXPIRED)
        order.status = OrderStatus.EXPIRED.value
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
                idempotency_key=f"order:{order.id}:unclaimed_expire:user_unfreeze",
            )
        reason = (
            "qr_expired_unclaimed"
            if order.qr_expires_at is not None and order.qr_expires_at <= now
            else "ttl_expired_unclaimed"
        )
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.expired",
            order_id=order.id,
            merchant_id=order.merchant_id,
            payload={"reason": reason},
        )
    if orders:
        await session.commit()
        settings = get_settings()
        for order in orders:
            await dispatch_order_status_webhook(session, settings=settings, order=order)
    return len(orders)


async def _handle_expired_processing_orders(
    session: AsyncSession, *, now: datetime
) -> int:
    """Reroute or expire processing orders whose TTL or dynamic QR has expired."""
    settings = get_settings()
    stmt = (
        select(Order.id)
        .where(
            Order.status == OrderStatus.PROCESSING.value,
            (Order.expires_at <= now)
            | (Order.qr_expires_at.is_not(None) & (Order.qr_expires_at <= now)),
        )
        .limit(100)
    )
    order_ids = list((await session.execute(stmt)).scalars().all())
    processed = 0
    for order_id in order_ids:
        updated_order = await reroute_or_expire_processing_order(
            session,
            settings=settings,
            order_id=order_id,
            actor_type=OwnerType.SYSTEM.value,
            now=now,
        )
        await dispatch_order_status_webhook(
            session, settings=settings, order=updated_order
        )
        processed += 1
    return processed


async def _handle_awaiting_receipt_timeouts(
    session: AsyncSession, *, now: datetime
) -> int:
    """Escalate orders from awaiting_receipt to on_hold when the upload grace period expires."""
    settings = get_settings()
    stmt = (
        select(Order)
        .where(
            Order.status == OrderStatus.AWAITING_RECEIPT.value,
            Order.receipt_buffer_until.is_not(None),
            Order.receipt_buffer_until <= now,
        )
        .with_for_update(skip_locked=True)
        .limit(100)
    )
    orders = list((await session.execute(stmt)).scalars().all())
    for order in orders:
        assert_transition_allowed(OrderStatus.AWAITING_RECEIPT, OrderStatus.ON_HOLD)
        order.status = OrderStatus.ON_HOLD.value
        order.on_hold_until = now + timedelta(seconds=settings.on_hold_timeout_seconds)
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.on_hold",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=order.trader_id,
            payload={"reason": "receipt_buffer_expired"},
        )
    if orders:
        await session.commit()
        for order in orders:
            await dispatch_order_status_webhook(session, settings=settings, order=order)
            if order.trader_id is not None:
                await notify_trader_order_status(
                    session,
                    settings=settings,
                    trader_id=order.trader_id,
                    order_id=order.id,
                    status_text="on_hold (время загрузки чека истекло)",
                )
    return len(orders)


async def _handle_on_hold_timeouts(session: AsyncSession, *, now: datetime) -> int:
    """Escalate orders from on_hold to dispute when the review window expires."""
    settings = get_settings()
    stmt = (
        select(Order)
        .where(
            Order.status == OrderStatus.ON_HOLD.value,
            Order.on_hold_until.is_not(None),
            Order.on_hold_until <= now,
        )
        .with_for_update(skip_locked=True)
        .limit(100)
    )
    orders = list((await session.execute(stmt)).scalars().all())
    escalated_orders: list[Order] = []
    for order in orders:
        assert_transition_allowed(OrderStatus.ON_HOLD, OrderStatus.DISPUTE)
        existing_dispute = (
            await session.execute(
                select(Dispute.id).where(Dispute.order_id == order.id)
            )
        ).scalar_one_or_none()
        if existing_dispute is None:
            session.add(
                Dispute(
                    order_id=order.id,
                    opened_by=OwnerType.SYSTEM.value,
                    reason="on_hold timeout exceeded without confirmed payment",
                )
            )
        order.status = OrderStatus.DISPUTE.value
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.dispute_opened",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=order.trader_id,
            payload={"reason": "on_hold_timeout"},
        )
        escalated_orders.append(order)
    if escalated_orders:
        await session.commit()
        for order in escalated_orders:
            await dispatch_order_status_webhook(session, settings=settings, order=order)
            if order.trader_id is not None:
                await notify_trader_order_status(
                    session,
                    settings=settings,
                    trader_id=order.trader_id,
                    order_id=order.id,
                    status_text="dispute (превышено время ожидания подтверждения оплаты)",
                )
    return len(escalated_orders)


async def _check_unresolved_dispute_slas(
    session: AsyncSession, *, now: datetime, sla_hours: int = 24
) -> int:
    """Detect open disputes exceeding arbitration SLA (24h), log alert and audit record."""
    cutoff = now - timedelta(hours=sla_hours)
    stmt = (
        select(Dispute)
        .where(
            Dispute.resolved_at.is_(None),
            Dispute.created_at <= cutoff,
        )
        .limit(100)
    )
    stale_disputes = list((await session.execute(stmt)).scalars().all())
    for dispute in stale_disputes:
        logger.warning(
            "Dispute arbitration SLA exceeded",
            extra={
                "extra_fields": {
                    "dispute_id": str(dispute.id),
                    "order_id": str(dispute.order_id),
                    "opened_at": dispute.created_at.isoformat(),
                }
            },
        )
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="dispute.sla_breach",
            order_id=dispute.order_id,
            payload={
                "dispute_id": str(dispute.id),
                "created_at": dispute.created_at.isoformat(),
                "sla_hours": sla_hours,
            },
        )
    if stale_disputes:
        await session.commit()
    return len(stale_disputes)


async def _heal_stuck_order_states(session: AsyncSession, *, now: datetime) -> int:
    """Safety net: detect and heal orders stuck in awaiting_receipt, on_hold, or orphan processing."""
    settings = get_settings()
    stmt_awaiting = (
        select(Order)
        .where(
            Order.status == OrderStatus.AWAITING_RECEIPT.value,
            Order.receipt_buffer_until.is_(None),
        )
        .with_for_update(skip_locked=True)
        .limit(50)
    )
    stuck_awaiting = list((await session.execute(stmt_awaiting)).scalars().all())
    for order in stuck_awaiting:
        order.status = OrderStatus.ON_HOLD.value
        order.on_hold_until = now + timedelta(seconds=settings.on_hold_timeout_seconds)
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.self_healed",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=order.trader_id,
            payload={"reason": "missing_receipt_buffer_timer_healed"},
        )

    stmt_on_hold = (
        select(Order)
        .where(
            Order.status == OrderStatus.ON_HOLD.value,
            Order.on_hold_until.is_(None),
        )
        .with_for_update(skip_locked=True)
        .limit(50)
    )
    stuck_on_hold = list((await session.execute(stmt_on_hold)).scalars().all())
    for order in stuck_on_hold:
        order.on_hold_until = now + timedelta(seconds=settings.on_hold_timeout_seconds)
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.self_healed",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=order.trader_id,
            payload={"reason": "missing_on_hold_timer_restored"},
        )

    stmt_orphan_proc = (
        select(Order)
        .where(
            Order.status == OrderStatus.PROCESSING.value,
            Order.trader_id.is_(None),
        )
        .with_for_update(skip_locked=True)
        .limit(50)
    )
    stuck_orphan_proc = list((await session.execute(stmt_orphan_proc)).scalars().all())
    for order in stuck_orphan_proc:
        rem_ttl = (order.expires_at - now).total_seconds()
        rem_qr = (
            (order.qr_expires_at - now).total_seconds()
            if order.qr_expires_at is not None
            else rem_ttl
        )
        if min(rem_ttl, rem_qr) > settings.qr_min_remaining_ttl_seconds:
            order.status = OrderStatus.CREATED.value
            order.accepted_at = None
            reason = "orphan_processing_rerouted_to_created"
        else:
            order.status = OrderStatus.EXPIRED.value
            reason = "orphan_processing_expired"
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.self_healed",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=None,
            payload={"reason": reason},
        )

    stmt_stale_trader = (
        select(Order)
        .where(
            Order.status == OrderStatus.CREATED.value,
            Order.trader_id.is_not(None),
        )
        .with_for_update(skip_locked=True)
        .limit(50)
    )
    stuck_stale_trader = list(
        (await session.execute(stmt_stale_trader)).scalars().all()
    )
    for order in stuck_stale_trader:
        order.trader_id = None
        order.accepted_at = None
        await record_audit_log(
            session,
            actor_type=OwnerType.SYSTEM.value,
            actor_id=None,
            action="order.self_healed",
            order_id=order.id,
            merchant_id=order.merchant_id,
            trader_id=None,
            payload={"reason": "stale_trader_id_cleared_from_created"},
        )

    total_healed = (
        len(stuck_awaiting)
        + len(stuck_on_hold)
        + len(stuck_orphan_proc)
        + len(stuck_stale_trader)
    )
    if total_healed > 0:
        await session.commit()
        for order in stuck_awaiting:
            await dispatch_order_status_webhook(session, settings=settings, order=order)
            if order.trader_id is not None:
                await notify_trader_order_status(
                    session,
                    settings=settings,
                    trader_id=order.trader_id,
                    order_id=order.id,
                    status_text="on_hold (восстановлен таймер ожидания чека)",
                )
        for order in stuck_orphan_proc:
            await dispatch_order_status_webhook(session, settings=settings, order=order)
    return total_healed


async def run_order_timers_cycle() -> dict[str, int]:
    """Execute one timer sweep across created, processing, awaiting_receipt, on_hold, and dispute SLAs."""
    now = datetime.now(UTC)
    session_factory = get_session_factory()
    async with session_factory() as session:
        expired_created = await _expire_unclaimed_created_orders(session, now=now)
        handled_processing = await _handle_expired_processing_orders(session, now=now)
        moved_on_hold = await _handle_awaiting_receipt_timeouts(session, now=now)
        escalated_disputes = await _handle_on_hold_timeouts(session, now=now)
        stale_disputes = await _check_unresolved_dispute_slas(session, now=now)
        healed_stuck = await _heal_stuck_order_states(session, now=now)

    return {
        "expired_created": expired_created,
        "handled_processing": handled_processing,
        "moved_on_hold": moved_on_hold,
        "escalated_disputes": escalated_disputes,
        "stale_disputes": stale_disputes,
        "healed_stuck": healed_stuck,
    }


@celery_app.task(name="p2p_api.tasks.timers.process_order_timers")
def process_order_timers() -> dict[str, int]:
    """Celery Beat task sweeping order TTL and SLA deadlines."""
    summary = run_async(run_order_timers_cycle())
    logger.info("Order timer sweep completed", extra={"extra_fields": summary})
    return summary
