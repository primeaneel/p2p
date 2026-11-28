"""Tests for SLA timers, expired orders handling, and stuck state self-healing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from conftest import TestDbSession, make_order
from p2p_api.db.models import (
    AuditLog,
    Dispute,
    Merchant,
    Order,
    OrderStatus,
    Trader,
)
from p2p_api.tasks.timers import (
    _check_unresolved_dispute_slas,
    _expire_unclaimed_created_orders,
    _handle_awaiting_receipt_timeouts,
    _handle_expired_processing_orders,
    _handle_on_hold_timeouts,
    _heal_stuck_order_states,
    process_order_timers,
    run_order_timers_cycle,
)
from pytest_mock import MockerFixture
from sqlalchemy import select


@pytest.mark.anyio
async def test_expire_unclaimed_created_orders(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Exp", api_key="m-exp", api_secret="m-exp-sec"
    )
    session.add(merchant)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-exp-1",
        status=OrderStatus.CREATED.value,
        amount_rub=Decimal("3000.00"),
        amount_usdt=Decimal("30.000000"),
        expires_at=now - timedelta(seconds=15),
    )
    session.add(order)
    await session.commit()

    mock_webhook = mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    expired = await _expire_unclaimed_created_orders(session, now=now)  # type: ignore[arg-type]
    assert expired == 1

    updated = (
        await session.execute(select(Order).where(Order.id == order.id))
    ).scalar_one()
    assert updated.status == OrderStatus.EXPIRED.value
    mock_webhook.assert_called_once()


@pytest.mark.anyio
async def test_handle_expired_processing_orders(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Proc", api_key="m-proc", api_secret="m-proc-sec"
    )
    session.add(merchant)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-proc-1",
        status=OrderStatus.PROCESSING.value,
        amount_rub=Decimal("5000.00"),
        amount_usdt=Decimal("50.000000"),
        expires_at=now - timedelta(seconds=5),
    )
    session.add(order)
    await session.commit()

    mock_reroute = mocker.patch(
        "p2p_api.tasks.timers.reroute_or_expire_processing_order",
        return_value=order,
    )
    mock_webhook = mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    processed = await _handle_expired_processing_orders(session, now=now)  # type: ignore[arg-type]
    assert processed == 1
    mock_reroute.assert_called_once()
    mock_webhook.assert_called_once()


@pytest.mark.anyio
async def test_handle_awaiting_receipt_timeouts(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Rcpt", api_key="m-rcpt", api_secret="m-rcpt-sec"
    )
    trader = Trader(
        id=uuid4(),
        name="T-Rcpt",
        api_key="t-rcpt-key",
        telegram_chat_id="tg_rcpt_1",
    )
    session.add(merchant)
    session.add(trader)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-rcpt-1",
        status=OrderStatus.AWAITING_RECEIPT.value,
        trader_id=trader.id,
        amount_rub=Decimal("1500.00"),
        amount_usdt=Decimal("15.000000"),
        expires_at=now + timedelta(minutes=5),
        receipt_buffer_until=now - timedelta(seconds=2),
    )
    session.add(order)
    await session.commit()

    mock_notify = mocker.patch(
        "p2p_api.tasks.timers.notify_trader_order_status", return_value=True
    )
    mock_webhook = mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    on_hold_count = await _handle_awaiting_receipt_timeouts(session, now=now)  # type: ignore[arg-type]
    assert on_hold_count == 1

    updated = (
        await session.execute(select(Order).where(Order.id == order.id))
    ).scalar_one()
    assert updated.status == OrderStatus.ON_HOLD.value
    assert updated.on_hold_until is not None
    mock_webhook.assert_called_once()
    mock_notify.assert_called_once()


@pytest.mark.anyio
async def test_handle_on_hold_timeouts_to_dispute(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Hold", api_key="m-hold", api_secret="m-hold-sec"
    )
    trader = Trader(
        id=uuid4(),
        name="T-Hold",
        api_key="t-hold-key",
        telegram_chat_id="tg_hold_1",
    )
    session.add(merchant)
    session.add(trader)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-hold-1",
        status=OrderStatus.ON_HOLD.value,
        trader_id=trader.id,
        amount_rub=Decimal("4000.00"),
        amount_usdt=Decimal("40.000000"),
        expires_at=now + timedelta(minutes=5),
        on_hold_until=now - timedelta(seconds=1),
    )
    session.add(order)
    await session.commit()

    mock_notify = mocker.patch(
        "p2p_api.tasks.timers.notify_trader_order_status", return_value=True
    )
    mock_webhook = mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    dispute_count = await _handle_on_hold_timeouts(session, now=now)  # type: ignore[arg-type]
    assert dispute_count == 1

    updated = (
        await session.execute(select(Order).where(Order.id == order.id))
    ).scalar_one()
    assert updated.status == OrderStatus.DISPUTE.value

    dispute = (
        await session.execute(select(Dispute).where(Dispute.order_id == order.id))
    ).scalar_one_or_none()
    assert dispute is not None

    mock_webhook.assert_called_once()
    mock_notify.assert_called_once()


@pytest.mark.anyio
async def test_check_unresolved_dispute_slas(test_db: TestDbSession) -> None:
    session = test_db.async_session
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Disp", api_key="m-disp", api_secret="m-disp-sec"
    )
    session.add(merchant)
    await session.commit()

    order_1 = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-disp-sla-1",
        expires_at=now + timedelta(minutes=10),
    )
    order_2 = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-disp-sla-2",
        expires_at=now + timedelta(minutes=10),
    )
    session.add(order_1)
    session.add(order_2)
    await session.commit()

    dispute_old = Dispute(
        id=uuid4(),
        order_id=order_1.id,
        opened_by="merchant",
        reason="No funds",
        created_at=now - timedelta(hours=26),
    )
    dispute_new = Dispute(
        id=uuid4(),
        order_id=order_2.id,
        opened_by="merchant",
        reason="Wait funds",
        created_at=now - timedelta(hours=2),
    )
    session.add(dispute_old)
    session.add(dispute_new)
    await session.commit()

    stale_count = await _check_unresolved_dispute_slas(
        session,
        now=now,
        sla_hours=24,  # type: ignore[arg-type]
    )
    assert stale_count == 1


@pytest.mark.anyio
async def test_heal_stuck_order_states(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )
    mocker.patch("p2p_api.tasks.timers.notify_trader_order_status", return_value=True)

    merchant = Merchant(
        id=uuid4(), name="M-Heal", api_key="m-heal", api_secret="m-heal-sec"
    )
    trader = Trader(
        id=uuid4(), name="T-Heal", api_key="t-heal-key", telegram_chat_id="tg-h"
    )
    session.add(merchant)
    session.add(trader)
    await session.commit()

    # Stuck in awaiting_receipt without receipt_buffer_until
    order_stuck_awaiting = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-stuck-1",
        status=OrderStatus.AWAITING_RECEIPT.value,
        trader_id=trader.id,
        expires_at=now + timedelta(minutes=5),
        receipt_buffer_until=None,
    )
    # Stuck in on_hold without on_hold_until
    order_stuck_hold = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-stuck-2",
        status=OrderStatus.ON_HOLD.value,
        trader_id=trader.id,
        expires_at=now + timedelta(minutes=5),
        on_hold_until=None,
    )
    session.add(order_stuck_awaiting)
    session.add(order_stuck_hold)
    await session.commit()

    healed = await _heal_stuck_order_states(session, now=now)  # type: ignore[arg-type]
    assert healed == 2

    ord1 = (
        await session.execute(select(Order).where(Order.id == order_stuck_awaiting.id))
    ).scalar_one()
    assert ord1.status == OrderStatus.ON_HOLD.value
    assert ord1.on_hold_until is not None

    ord2 = (
        await session.execute(select(Order).where(Order.id == order_stuck_hold.id))
    ).scalar_one()
    assert ord2.status == OrderStatus.ON_HOLD.value
    assert ord2.on_hold_until is not None


@pytest.mark.anyio
async def test_timers_cycle_and_celery_task(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    factory = test_db.session_factory
    mocker.patch("p2p_api.tasks.timers.get_session_factory", return_value=factory)

    summary = await run_order_timers_cycle()
    assert summary["expired_created"] == 0
    assert summary["handled_processing"] == 0
    assert summary["moved_on_hold"] == 0
    assert summary["escalated_disputes"] == 0

    task_summary = process_order_timers()
    assert task_summary == summary


@pytest.mark.anyio
async def test_expire_unclaimed_created_orders_qr_expired(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-QRExp", api_key="m-qrexp", api_secret="m-qrexp-sec"
    )
    session.add(merchant)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-qrexp-1",
        status=OrderStatus.CREATED.value,
        amount_rub=Decimal("3000.00"),
        amount_usdt=Decimal("30.000000"),
        expires_at=now + timedelta(minutes=5),  # Order TTL not expired
        qr_expires_at=now - timedelta(seconds=10),  # QR TTL expired!
    )
    session.add(order)
    await session.commit()

    mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    expired = await _expire_unclaimed_created_orders(session, now=now)  # type: ignore[arg-type]
    assert expired == 1

    updated = (
        await session.execute(select(Order).where(Order.id == order.id))
    ).scalar_one()
    assert updated.status == OrderStatus.EXPIRED.value

    audit = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.order_id == order.id, AuditLog.action == "order.expired"
            )
        )
    ).scalar_one()
    assert audit.payload_sanitized == {"reason": "qr_expired_unclaimed"}


@pytest.mark.anyio
async def test_heal_stuck_orphan_processing_and_stale_trader(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    now = datetime.now(UTC)
    mocker.patch(
        "p2p_api.tasks.timers.dispatch_order_status_webhook", return_value=None
    )

    merchant = Merchant(
        id=uuid4(), name="M-Heal2", api_key="m-h2-key", api_secret="m-h2-sec"
    )
    trader = Trader(id=uuid4(), name="T-Heal2", api_key="t-h2-key")
    session.add(merchant)
    session.add(trader)
    await session.commit()

    # Orphan processing order (no trader assigned)
    order_orphan_proc = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-orphan-1",
        status=OrderStatus.PROCESSING.value,
        trader_id=None,
        expires_at=now + timedelta(minutes=5),
        qr_expires_at=now + timedelta(minutes=5),
    )
    # Stale trader on created order
    order_stale_trader = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-stale-t-1",
        status=OrderStatus.CREATED.value,
        trader_id=trader.id,
        expires_at=now + timedelta(minutes=5),
    )
    session.add(order_orphan_proc)
    session.add(order_stale_trader)
    await session.commit()

    healed = await _heal_stuck_order_states(session, now=now)  # type: ignore[arg-type]
    assert healed == 2

    ord1 = (
        await session.execute(select(Order).where(Order.id == order_orphan_proc.id))
    ).scalar_one()
    assert ord1.status == OrderStatus.CREATED.value
    assert ord1.trader_id is None

    ord2 = (
        await session.execute(select(Order).where(Order.id == order_stale_trader.id))
    ).scalar_one()
    assert ord2.status == OrderStatus.CREATED.value
    assert ord2.trader_id is None


@pytest.mark.anyio
async def test_check_unresolved_dispute_slas_records_audit_log(
    test_db: TestDbSession,
) -> None:
    session = test_db.async_session
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    merchant = Merchant(
        id=uuid4(), name="M-DispAudit", api_key="m-da-key", api_secret="m-da-sec"
    )
    session.add(merchant)
    await session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-disp-audit-1",
        expires_at=now + timedelta(minutes=10),
    )
    session.add(order)
    await session.commit()

    dispute = Dispute(
        id=uuid4(),
        order_id=order.id,
        opened_by="merchant",
        reason="Overdue dispute",
        created_at=now - timedelta(hours=30),
    )
    session.add(dispute)
    await session.commit()

    stale_count = await _check_unresolved_dispute_slas(
        session,
        now=now,
        sla_hours=24,  # type: ignore[arg-type]
    )
    assert stale_count == 1

    audit = (
        await session.execute(
            select(AuditLog).where(
                AuditLog.order_id == order.id, AuditLog.action == "dispute.sla_breach"
            )
        )
    ).scalar_one()
    assert audit.payload_sanitized["sla_hours"] == 24
