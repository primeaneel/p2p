"""Order matching, pool discovery, acceptance, receipt buffering, and rerouting lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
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
    InvalidOrderStateError,
    OrderAmountOutOfTierLimitsError,
    OrderNotFoundError,
    ResourceNotFoundError,
    TooManyCancellationsError,
    TraderOfflineError,
)
from p2p_domain.finance import ZERO_USDT, quantize_rub, quantize_usdt
from p2p_domain.state_machine import assert_transition_allowed
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Dispute,
    Order,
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
)
from p2p_api.services.notifications import notify_trader_order_status

if TYPE_CHECKING:
    from redis.asyncio import Redis


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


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


async def accept_order_by_trader(
    session: AsyncSession,
    *,
    redis_client: Redis | None,
    settings: Settings,
    order_id: UUID,
    trader: Trader,
    now: datetime | None = None,
    notify_trader_fn: Callable[..., Any] | None = None,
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

        notify_fn = notify_trader_fn or notify_trader_order_status
        await notify_fn(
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
    notify_trader_fn: Callable[..., Any] | None = None,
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

    notify_fn = notify_trader_fn or notify_trader_order_status
    await notify_fn(
        session,
        settings=settings,
        trader_id=trader_id,
        order_id=order.id,
        status_text="Ожидание загрузки чека зафиксировано",
    )
    return order


async def reroute_or_expire_processing_order(
    session: AsyncSession,
    *,
    settings: Settings,
    order_id: UUID,
    actor_type: str,
    trader_id: UUID | None = None,
    now: datetime | None = None,
    notify_trader_fn: Callable[..., Any] | None = None,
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
        notify_fn = notify_trader_fn or notify_trader_order_status
        await notify_fn(
            session,
            settings=settings,
            trader_id=assigned_trader_id,
            order_id=order.id,
            status_text=f"Заказ снят, статус: {order.status}",
        )
    return order
