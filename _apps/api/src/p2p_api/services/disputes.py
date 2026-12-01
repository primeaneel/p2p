"""Dispute resolution, messaging, and arbitration workflows."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from p2p_domain.enums import (
    AccountType,
    DisputeVerdict,
    LedgerDirection,
    LedgerReferenceType,
    OrderStatus,
    OwnerType,
)
from p2p_domain.exceptions import (
    IdempotencyConflictError,
    InvalidOrderStateError,
    InvalidPayloadError,
    InvalidStateTransitionError,
    NotFoundError,
    OrderNotFoundError,
    ResourceNotFoundError,
)
from p2p_domain.finance import (
    ZERO_USDT,
    quantize_rub,
    quantize_usdt,
    recalculate_expired_paid,
)
from p2p_domain.state_machine import assert_transition_allowed
from p2p_observability.logging import bind_log_context
from p2p_storage.s3 import S3ReceiptStorage
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings, get_settings
from p2p_api.db.models import (
    Dispute,
    DisputeMessage,
    LedgerEntry,
    Merchant,
    Order,
    Trader,
    TraderBankAccount,
)
from p2p_api.services.audit import record_audit_log
from p2p_api.services.ledger import (
    LedgerLine,
    get_or_create_account,
    post_transaction,
    re_reserve_from_available_or_insurance,
    release_trader_escrow,
    settle_paid_order,
    settle_paid_user_order,
)
from p2p_api.services.notifications import notify_trader_order_status
from p2p_api.services.receipts import upload_and_record_dispute_receipt

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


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
        resolved_settings = settings or get_settings()
        await notify_trader_order_status(
            session,
            settings=resolved_settings,
            trader_id=order.trader_id,
            order_id=order.id,
            status_text=f"dispute (мерчант открыл апелляцию: {reason})",
        )
    return dispute, order, True


async def _resolve_user_dispute_failed(
    session: AsyncSession,
    *,
    order: Order,
    dispute: Dispute,
    trader: Trader,
    already_settled: bool,
    current_time: datetime,
) -> None:
    """Execute cancellation and refund for a user order failed in arbitration."""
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
        trader_payout = quantize_usdt(order.amount_usdt + order.trader_spread_usdt)
        platform_net_fee = quantize_usdt(
            order.platform_fee_usdt - order.trader_spread_usdt
        )
        total_user_usdt = quantize_usdt(order.amount_usdt + order.platform_fee_usdt)
        await post_transaction(
            session,
            lines=[
                LedgerLine(trader_avail.id, LedgerDirection.DEBIT, trader_payout),
                LedgerLine(fee_acc.id, LedgerDirection.DEBIT, platform_net_fee),
                LedgerLine(user_avail.id, LedgerDirection.CREDIT, total_user_usdt),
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
        total_user_usdt = quantize_usdt(order.amount_usdt + order.platform_fee_usdt)
        await post_transaction(
            session,
            lines=[
                LedgerLine(user_frozen.id, LedgerDirection.DEBIT, total_user_usdt),
                LedgerLine(user_avail.id, LedgerDirection.CREDIT, total_user_usdt),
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


async def _resolve_user_dispute_paid(
    session: AsyncSession,
    *,
    order: Order,
    dispute: Dispute,
    trader: Trader,
    already_settled: bool,
    actual_rate: Decimal | None,
    current_time: datetime,
) -> None:
    """Execute settlement for a user order confirmed paid in arbitration."""
    if not already_settled:
        is_overdue = current_time > _as_utc(order.expires_at)
        if is_overdue and actual_rate is not None and actual_rate > Decimal("0"):
            effective_rate = max(order.rate_locked, actual_rate)
            recalc_usdt = quantize_usdt(order.amount_rub / effective_rate)
            delta_usdt = max(ZERO_USDT, quantize_usdt(order.amount_usdt - recalc_usdt))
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
                        LedgerLine(user_frozen.id, LedgerDirection.DEBIT, delta_usdt),
                        LedgerLine(user_avail.id, LedgerDirection.CREDIT, delta_usdt),
                    ],
                    reference_type=LedgerReferenceType.DISPUTE,
                    reference_id=order.id,
                    idempotency_key=f"dispute:{dispute.id}:rate_delta_refund",
                )
                order.amount_usdt = recalc_usdt

        assert order.user_id is not None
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


async def _resolve_user_dispute_penalty(
    session: AsyncSession,
    *,
    order: Order,
    dispute: Dispute,
    trader: Trader,
    already_settled: bool,
    penalty_usdt: Decimal,
) -> None:
    """Execute penalty resolution against trader and refund user."""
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
        trader_payout = quantize_usdt(order.amount_usdt + order.trader_spread_usdt)
        platform_net_fee = quantize_usdt(
            order.platform_fee_usdt - order.trader_spread_usdt
        )
        total_user_usdt = quantize_usdt(order.amount_usdt + order.platform_fee_usdt)
        await post_transaction(
            session,
            lines=[
                LedgerLine(trader_avail.id, LedgerDirection.DEBIT, trader_payout),
                LedgerLine(fee_acc.id, LedgerDirection.DEBIT, platform_net_fee),
                LedgerLine(user_avail.id, LedgerDirection.CREDIT, total_user_usdt),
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
        total_user_usdt = quantize_usdt(order.amount_usdt + order.platform_fee_usdt)
        await post_transaction(
            session,
            lines=[
                LedgerLine(user_frozen.id, LedgerDirection.DEBIT, total_user_usdt),
                LedgerLine(user_avail.id, LedgerDirection.CREDIT, total_user_usdt),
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
            LedgerLine(trader_frozen.id, LedgerDirection.DEBIT, order.amount_usdt),
        ]
        if fine > ZERO_USDT:
            penalty_lines.append(LedgerLine(fee_acc.id, LedgerDirection.CREDIT, fine))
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


async def _resolve_merchant_dispute(
    session: AsyncSession,
    *,
    order: Order,
    dispute: Dispute,
    trader: Trader,
    merchant: Merchant,
    verdict: DisputeVerdict,
    actual_rate: Decimal | None,
    penalty_usdt: Decimal,
    already_settled: bool,
    current_time: datetime,
) -> None:
    """Resolve legacy merchant dispute with standard ledger settlements."""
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
            merchant_payout = quantize_usdt(order.amount_usdt - order.platform_fee_usdt)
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
                            LedgerLine(fee_acc.id, LedgerDirection.CREDIT, clawback),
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
                penalty_lines = []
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
            await _resolve_user_dispute_failed(
                session,
                order=order,
                dispute=dispute,
                trader=trader,
                already_settled=already_settled,
                current_time=current_time,
            )
        elif verdict == DisputeVerdict.RESOLVED_PAID:
            await _resolve_user_dispute_paid(
                session,
                order=order,
                dispute=dispute,
                trader=trader,
                already_settled=already_settled,
                actual_rate=actual_rate,
                current_time=current_time,
            )
        else:
            await _resolve_user_dispute_penalty(
                session,
                order=order,
                dispute=dispute,
                trader=trader,
                already_settled=already_settled,
                penalty_usdt=penalty_usdt,
            )
    elif merchant is not None:
        await _resolve_merchant_dispute(
            session,
            order=order,
            dispute=dispute,
            trader=trader,
            merchant=merchant,
            verdict=verdict,
            actual_rate=actual_rate,
            penalty_usdt=penalty_usdt,
            already_settled=already_settled,
            current_time=current_time,
        )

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


async def add_dispute_message(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    order_id: UUID | None = None,
    dispute_id: UUID | None = None,
    sender_type: str,
    sender_id: str | None,
    message: str,
    attachment_storage_key: str | None = None,
    attachment_bytes: bytes | None = None,
    attachment_content_type: str | None = None,
    attachment_filename: str | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
) -> DisputeMessage:
    """Append a comment and optional evidence file to an existing dispute thread."""
    if dispute_id is None and order_id is None:
        raise ValueError("Either dispute_id or order_id must be provided")

    resolved_dispute_id: UUID
    resolved_order: Order | None = None

    if order_id is not None:
        order = (
            await session.execute(select(Order).where(Order.id == order_id))
        ).scalar_one_or_none()
        if order is None:
            raise OrderNotFoundError()
        if merchant_id is not None and order.merchant_id != merchant_id:
            raise OrderNotFoundError()
        if trader_id is not None and order.trader_id != trader_id:
            raise OrderNotFoundError()
        resolved_order = order

        dispute = (
            await session.execute(select(Dispute).where(Dispute.order_id == order.id))
        ).scalar_one_or_none()
        if dispute is None:
            raise InvalidOrderStateError("No dispute exists for this order")
        resolved_dispute_id = dispute.id
    else:
        assert dispute_id is not None
        dispute = (
            await session.execute(select(Dispute).where(Dispute.id == dispute_id))
        ).scalar_one_or_none()
        if dispute is None:
            raise NotFoundError(f"Dispute {dispute_id} not found")
        resolved_dispute_id = dispute.id
        resolved_order = (
            await session.execute(select(Order).where(Order.id == dispute.order_id))
        ).scalar_one_or_none()

    storage_key: str | None = attachment_storage_key
    if attachment_bytes and settings is not None and resolved_order is not None:
        storage_key = await S3ReceiptStorage(settings).upload_dispute_attachment(
            order_id=resolved_order.id,
            content=attachment_bytes,
            content_type=attachment_content_type or "application/octet-stream",
            filename=attachment_filename or "evidence.bin",
        )

    msg = DisputeMessage(
        dispute_id=resolved_dispute_id,
        sender_type=sender_type,
        sender_id=sender_id,
        message=message.strip(),
        attachment_storage_key=storage_key,
    )
    session.add(msg)
    if resolved_order is not None:
        await record_audit_log(
            session,
            actor_type=sender_type,
            actor_id=sender_id,
            action="dispute.message_added",
            order_id=resolved_order.id,
            merchant_id=resolved_order.merchant_id,
            trader_id=resolved_order.trader_id,
            payload={"has_attachment": storage_key is not None},
        )
    await session.commit()
    await session.refresh(msg)
    return msg


async def list_dispute_messages(
    session: AsyncSession,
    *,
    order_id: UUID | None = None,
    dispute_id: UUID | None = None,
    merchant_id: UUID | None = None,
    trader_id: UUID | None = None,
) -> list[DisputeMessage]:
    """Fetch all messages in an active dispute thread ordered chronologically."""
    if dispute_id is not None:
        resolved_dispute_id = dispute_id
    elif order_id is not None:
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
        resolved_dispute_id = dispute.id
    else:
        raise ValueError("Either dispute_id or order_id must be provided")

    stmt = (
        select(DisputeMessage)
        .where(DisputeMessage.dispute_id == resolved_dispute_id)
        .order_by(DisputeMessage.created_at.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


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
