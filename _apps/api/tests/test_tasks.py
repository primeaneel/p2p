"""Comprehensive tests for Celery background tasks, maintenance, timers, and notifications."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import fakeredis
import httpx
import pytest
from p2p_api.core.config import Settings
from p2p_api.db.base import Base
from p2p_api.db.models import (
    Account,
    AccountType,
    AuditLog,
    Dispute,
    Merchant,
    Order,
    OrderStatus,
    OwnerType,
    Trader,
    TraderBankAccount,
    TraderCancellation,
    WebhookDelivery,
)
from p2p_api.tasks.celery_app import check_celery_broker_health
from p2p_api.tasks.maintenance import (
    cleanup_old_cancellations,
    offline_depleted_traders,
    refresh_exchange_rate_cache,
    refresh_rate_cache_task,
    reset_daily_bank_limits,
    run_maintenance_cycle,
    run_maintenance_task,
    unlock_expired_insurance_deposits,
)
from p2p_api.tasks.notifications import (
    dispatch_telegram_notification,
    enqueue_telegram_notification,
)
from p2p_api.tasks.timers import (
    _check_unresolved_dispute_slas,
    _expire_unclaimed_created_orders,
    _handle_awaiting_receipt_timeouts,
    _handle_expired_processing_orders,
    _handle_on_hold_timeouts,
    process_order_timers,
    run_order_timers_cycle,
)
from p2p_api.tasks.webhooks import (
    deliver_order_webhook,
    enqueue_order_webhook,
    redeliver_order_webhook_async,
    redeliver_order_webhook_task,
)
from pytest_mock import MockerFixture
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


class _AsyncSessionAdapter:
    def __init__(self, sync_session: Session) -> None:
        self._sync = sync_session

    def add(self, instance: object) -> None:
        self._sync.add(instance)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._sync.execute(statement, *args, **kwargs)

    async def flush(self, objects: Sequence[Any] | None = None) -> None:
        self._sync.flush(objects)

    async def commit(self) -> None:
        self._sync.commit()

    async def refresh(self, instance: object) -> None:
        self._sync.refresh(instance)

    async def rollback(self) -> None:
        self._sync.rollback()

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._sync.scalar(statement, *args, **kwargs)


class _SessionFactoryAdapter:
    def __init__(self, async_session: _AsyncSessionAdapter) -> None:
        self._session = async_session

    def __call__(self) -> _SessionFactoryAdapter:
        return self

    async def __aenter__(self) -> _AsyncSessionAdapter:
        return self._session

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass


@pytest.fixture
def test_db() -> tuple[_AsyncSessionAdapter, _SessionFactoryAdapter]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sync_session = factory()
    async_session = _AsyncSessionAdapter(sync_session)
    session_factory = _SessionFactoryAdapter(async_session)
    return async_session, session_factory


def _make_order(
    *,
    id: UUID | None = None,
    merchant_id: UUID,
    merchant_order_id: str,
    status: str = OrderStatus.CREATED.value,
    trader_id: UUID | None = None,
    amount_rub: Decimal = Decimal("1000.00"),
    amount_usdt: Decimal = Decimal("10.000000"),
    rate_locked: Decimal = Decimal("100.000000"),
    platform_fee_usdt: Decimal = Decimal("0.200000"),
    trader_spread_usdt: Decimal = Decimal("0.150000"),
    qr_payload: str = "https://qr.nspk.ru/test-order",
    qr_hash: str | None = None,
    webhook_url: str = "https://merchant.example/webhook",
    expires_at: datetime,
    receipt_buffer_until: datetime | None = None,
    on_hold_until: datetime | None = None,
) -> Order:
    return Order(
        id=id or uuid4(),
        merchant_id=merchant_id,
        merchant_order_id=merchant_order_id,
        trader_id=trader_id,
        status=status,
        amount_rub=amount_rub,
        amount_usdt=amount_usdt,
        rate_locked=rate_locked,
        platform_fee_usdt=platform_fee_usdt,
        trader_spread_usdt=trader_spread_usdt,
        qr_payload=qr_payload,
        qr_hash=qr_hash or str(uuid4().hex),
        webhook_url=webhook_url,
        expires_at=expires_at,
        receipt_buffer_until=receipt_buffer_until,
        on_hold_until=on_hold_until,
    )


@pytest.mark.anyio
async def test_reset_daily_bank_limits(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
) -> None:
    session, _ = test_db
    now = datetime(2026, 11, 28, 14, 0, 0, tzinfo=UTC)
    yesterday = now - timedelta(days=1)

    trader = Trader(
        id=uuid4(),
        name="Trader Bank Limits",
        api_key="t-bank-key",
        is_online=True,
    )
    session.add(trader)
    await session.commit()

    acc_needs_reset = TraderBankAccount(
        id=uuid4(),
        trader_id=trader.id,
        bank_name="Sber",
        account_label="Card 1",
        daily_limit_rub=Decimal("100000.00"),
        daily_used_rub=Decimal("25000.00"),
        daily_reset_at=yesterday,
        is_active=True,
    )
    acc_already_reset = TraderBankAccount(
        id=uuid4(),
        trader_id=trader.id,
        bank_name="T-Bank",
        account_label="Card 2",
        daily_limit_rub=Decimal("100000.00"),
        daily_used_rub=Decimal("15000.00"),
        daily_reset_at=now,
        is_active=True,
    )
    session.add(acc_needs_reset)
    session.add(acc_already_reset)
    await session.commit()

    reset_count = await reset_daily_bank_limits(session, now=now)  # type: ignore[arg-type]
    assert reset_count == 1

    updated_1 = (
        await session.execute(
            select(TraderBankAccount).where(TraderBankAccount.id == acc_needs_reset.id)
        )
    ).scalar_one()
    assert updated_1.daily_used_rub == Decimal("0.00")
    assert updated_1.daily_reset_at == now

    updated_2 = (
        await session.execute(
            select(TraderBankAccount).where(
                TraderBankAccount.id == acc_already_reset.id
            )
        )
    ).scalar_one()
    assert updated_2.daily_used_rub == Decimal("15000.00")


@pytest.mark.anyio
async def test_unlock_expired_insurance_deposits(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
) -> None:
    session, _ = test_db
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)

    trader_expired = Trader(
        id=uuid4(),
        name="Trader Expired Lock",
        api_key="t-lock-exp",
        insurance_locked_until=now - timedelta(minutes=10),
    )
    trader_active = Trader(
        id=uuid4(),
        name="Trader Active Lock",
        api_key="t-lock-act",
        insurance_locked_until=now + timedelta(days=3),
    )
    session.add(trader_expired)
    session.add(trader_active)
    await session.commit()

    unlocked_count = await unlock_expired_insurance_deposits(session, now=now)  # type: ignore[arg-type]
    assert unlocked_count == 1

    t1 = (
        await session.execute(select(Trader).where(Trader.id == trader_expired.id))
    ).scalar_one()
    assert t1.insurance_locked_until is None

    t2 = (
        await session.execute(select(Trader).where(Trader.id == trader_active.id))
    ).scalar_one()
    assert t2.insurance_locked_until is not None

    audit_entry = (
        await session.execute(
            select(AuditLog).where(AuditLog.trader_id == trader_expired.id)
        )
    ).scalar_one_or_none()
    assert audit_entry is not None
    assert audit_entry.action == "trader.insurance_unlocked"


@pytest.mark.anyio
async def test_cleanup_old_cancellations(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
) -> None:
    session, _ = test_db
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)

    trader = Trader(id=uuid4(), name="Trader Canceller", api_key="t-cancel")
    merchant = Merchant(
        id=uuid4(), name="M-Cancel", api_key="m-cancel-key", api_secret="m-cancel-sec"
    )
    session.add(trader)
    session.add(merchant)
    await session.commit()

    order = _make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-ord-cancel",
        expires_at=now + timedelta(minutes=10),
    )
    session.add(order)
    await session.commit()

    old_cancel = TraderCancellation(
        id=uuid4(),
        trader_id=trader.id,
        order_id=order.id,
        created_at=now - timedelta(hours=25),
    )
    recent_cancel = TraderCancellation(
        id=uuid4(),
        trader_id=trader.id,
        order_id=order.id,
        created_at=now - timedelta(hours=2),
    )
    session.add(old_cancel)
    session.add(recent_cancel)
    await session.commit()

    deleted = await cleanup_old_cancellations(
        session,
        max_age_hours=24,
        now=now,  # type: ignore[arg-type]
    )
    assert deleted == 1

    remaining = list(
        (await session.execute(select(TraderCancellation))).scalars().all()
    )
    assert len(remaining) == 1
    assert remaining[0].id == recent_cancel.id


@pytest.mark.anyio
async def test_refresh_exchange_rate_cache(mocker: MockerFixture) -> None:
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    settings = Settings(
        rate_provider_url="http://mock-rate/v1/rates/usdt-rub",
        rate_provider_timeout_seconds=2.0,
        rate_cache_ttl_seconds=60,
    )

    mock_response = mocker.MagicMock()
    mock_response.raise_for_status.return_value = None
    mock_response.json.return_value = {"rate": "97.250000"}
    mocker.patch(
        "httpx.AsyncClient.get",
        new=mocker.AsyncMock(return_value=mock_response),
    )

    rate = await refresh_exchange_rate_cache(settings=settings, redis_client=fake_redis)
    assert rate == Decimal("97.250000")
    cached = await fake_redis.get("rate:usdt_rub:latest")
    assert cached == "97.250000"


@pytest.mark.anyio
async def test_maintenance_cycle_and_celery_task(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    _, factory = test_db
    mocker.patch("p2p_api.tasks.maintenance.get_session_factory", return_value=factory)
    mocker.patch(
        "p2p_api.tasks.maintenance.refresh_exchange_rate_cache",
        return_value=Decimal("95.000000"),
    )

    summary = await run_maintenance_cycle()
    assert "daily_limits_reset" in summary
    assert "insurance_unlocked" in summary
    assert "cancellations_cleaned" in summary

    task_summary = run_maintenance_task()
    assert task_summary == summary

    cached_rate_str = refresh_rate_cache_task()
    assert cached_rate_str == "95.000000"


@pytest.mark.anyio
async def test_expire_unclaimed_created_orders(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, _ = test_db
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Exp", api_key="m-exp", api_secret="m-exp-sec"
    )
    session.add(merchant)
    await session.commit()

    order = _make_order(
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
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, _ = test_db
    now = datetime.now(UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Proc", api_key="m-proc", api_secret="m-proc-sec"
    )
    session.add(merchant)
    await session.commit()

    order = _make_order(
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
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, _ = test_db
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

    order = _make_order(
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
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, _ = test_db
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

    order = _make_order(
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
async def test_timers_cycle_and_celery_task(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    _, factory = test_db
    mocker.patch("p2p_api.tasks.timers.get_session_factory", return_value=factory)

    summary = await run_order_timers_cycle()
    assert summary["expired_created"] == 0
    assert summary["handled_processing"] == 0
    assert summary["moved_on_hold"] == 0
    assert summary["escalated_disputes"] == 0

    task_summary = process_order_timers()
    assert task_summary == summary


def test_deliver_order_webhook_success_and_failure(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, factory = test_db
    mocker.patch("p2p_api.tasks.webhooks.get_session_factory", return_value=factory)

    order_id = str(uuid4())
    payload = {
        "event_id": f"evt-{uuid4()}",
        "order_id": order_id,
        "merchant_order_id": "m-wh-1",
        "status": "completed",
        "amount_rub": "1000.00",
        "amount_usdt": "10.000000",
        "rate_locked": "100.000000",
    }

    mock_resp = httpx.Response(200, json={"ok": True})
    mocker.patch.object(httpx.Client, "post", return_value=mock_resp)

    deliver_order_webhook(
        webhook_url="https://merchant.example/webhook",
        merchant_id=str(uuid4()),
        merchant_secret="test-secret",
        payload=payload,
    )

    deliveries = session._sync.execute(select(WebhookDelivery)).scalars().all()
    assert len(deliveries) >= 1
    assert deliveries[0].is_success is True
    assert deliveries[0].response_status_code == 200

    # Failure case with retries exhausted
    mock_error_resp = httpx.Response(500, json={"error": "failed"})
    mocker.patch.object(httpx.Client, "post", return_value=mock_error_resp)

    # Execute with exhausted retries via Celery apply
    res = deliver_order_webhook.apply(
        kwargs={
            "webhook_url": "https://merchant.example/webhook",
            "merchant_id": str(uuid4()),
            "merchant_secret": "test-secret",
            "payload": payload,
        },
        retries=10,
    )
    assert res.state == "SUCCESS"


def test_enqueue_order_webhook(mocker: MockerFixture) -> None:
    mock_delay = mocker.patch.object(deliver_order_webhook, "delay")
    enqueue_order_webhook(
        webhook_url="https://merchant.example/hook",
        merchant_id="m-1",
        merchant_secret="sec",
        order_id=str(uuid4()),
        merchant_order_id="mo-1",
        status="completed",
        amount_rub="500.00",
        amount_usdt="5.000000",
        rate_locked="100.000000",
    )
    mock_delay.assert_called_once()


def test_dispatch_telegram_notification(mocker: MockerFixture) -> None:
    mocker.patch("p2p_api.tasks.notifications.send_telegram_alert", return_value=True)
    result = dispatch_telegram_notification(chat_id="12345", text="Order alert")
    assert result is True

    # Error handling with retry and exhausted retries
    mocker.patch("p2p_api.tasks.notifications.send_telegram_alert", return_value=False)

    res_retry = dispatch_telegram_notification.apply(
        kwargs={"chat_id": "12345", "text": "Order alert"},
        retries=0,
    )
    assert res_retry.state == "SUCCESS"

    res_exhausted = dispatch_telegram_notification.apply(
        kwargs={"chat_id": "12345", "text": "Order alert"},
        retries=10,
    )
    assert res_exhausted.result is False


def test_enqueue_telegram_notification(mocker: MockerFixture) -> None:
    mock_delay = mocker.patch.object(dispatch_telegram_notification, "delay")
    enqueue_telegram_notification(chat_id="12345", text="Alert")
    mock_delay.assert_called_once_with(chat_id="12345", text="Alert")


@pytest.mark.anyio
async def test_offline_depleted_traders(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, _ = test_db
    mocker.patch("p2p_api.tasks.maintenance.enqueue_telegram_notification")

    trader_low = Trader(
        id=uuid4(),
        name="T-Low",
        api_key="t-low-key",
        is_online=True,
        telegram_chat_id="tg-low",
    )
    acc_low = Account(
        id=uuid4(),
        account_type=AccountType.TRADER_AVAILABLE.value,
        owner_type=OwnerType.TRADER.value,
        owner_id=trader_low.id,
        owner_key=f"trader:{trader_low.id}:available",
        balance_usdt=Decimal("5.000000"),
    )

    trader_ok = Trader(
        id=uuid4(),
        name="T-Ok",
        api_key="t-ok-key",
        is_online=True,
        telegram_chat_id="tg-ok",
    )
    acc_ok = Account(
        id=uuid4(),
        account_type=AccountType.TRADER_AVAILABLE.value,
        owner_type=OwnerType.TRADER.value,
        owner_id=trader_ok.id,
        owner_key=f"trader:{trader_ok.id}:available",
        balance_usdt=Decimal("50.000000"),
    )

    session.add(trader_low)
    session.add(acc_low)
    session.add(trader_ok)
    session.add(acc_ok)
    await session.commit()

    offlined = await offline_depleted_traders(
        session,
        min_balance_usdt=Decimal("15.000000"),  # type: ignore[arg-type]
    )
    assert offlined == 1

    t_low = (
        await session.execute(select(Trader).where(Trader.id == trader_low.id))
    ).scalar_one()
    assert t_low.is_online is False

    t_ok = (
        await session.execute(select(Trader).where(Trader.id == trader_ok.id))
    ).scalar_one()
    assert t_ok.is_online is True


@pytest.mark.anyio
async def test_check_unresolved_dispute_slas(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
) -> None:
    session, _ = test_db
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    merchant = Merchant(
        id=uuid4(), name="M-Disp", api_key="m-disp", api_secret="m-disp-sec"
    )
    session.add(merchant)
    await session.commit()

    order_1 = _make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-disp-sla-1",
        expires_at=now + timedelta(minutes=10),
    )
    order_2 = _make_order(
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
async def test_redeliver_order_webhook(
    test_db: tuple[_AsyncSessionAdapter, _SessionFactoryAdapter],
    mocker: MockerFixture,
) -> None:
    session, factory = test_db
    mocker.patch("p2p_api.tasks.webhooks.get_session_factory", return_value=factory)
    mock_delay = mocker.patch.object(deliver_order_webhook, "delay")

    merchant = Merchant(
        id=uuid4(), name="M-Redeliver", api_key="m-redel", api_secret="m-redel-sec"
    )
    session.add(merchant)
    await session.commit()

    order = _make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-redel-1",
        status=OrderStatus.PAID.value,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    session.add(order)
    await session.commit()

    settings = Settings()
    success = await redeliver_order_webhook_async(
        session,
        settings=settings,
        order_id=order.id,  # type: ignore[arg-type]
    )
    assert success is True
    assert mock_delay.call_count == 1

    # Test Celery task wrapper
    task_success = redeliver_order_webhook_task(str(order.id))
    assert task_success is True
    assert mock_delay.call_count == 2


def test_check_celery_broker_health(mocker: MockerFixture) -> None:
    mock_conn = mocker.MagicMock()
    mock_conn.__enter__.return_value = mock_conn
    mock_app = mocker.MagicMock()
    mock_app.connection_for_read.return_value = mock_conn

    assert check_celery_broker_health(mock_app) is True

    mock_app.connection_for_read.side_effect = RuntimeError("broker unreachable")
    assert check_celery_broker_health(mock_app) is False
