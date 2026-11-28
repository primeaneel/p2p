"""Tests for periodic maintenance background tasks and Celery job wrappers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import fakeredis
import pytest
from conftest import TestDbSession, make_order
from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Account,
    AccountType,
    AuditLog,
    Merchant,
    OwnerType,
    Trader,
    TraderBankAccount,
    TraderCancellation,
    WebhookDelivery,
    Withdrawal,
    WithdrawalStatus,
)
from p2p_api.tasks.maintenance import (
    PLATFORM_METRICS_CACHE_KEY,
    cleanup_old_cancellations,
    monitor_stale_withdrawals,
    offline_depleted_traders,
    prune_old_webhook_deliveries,
    refresh_exchange_rate_cache,
    refresh_rate_cache_task,
    reset_daily_bank_limits,
    run_maintenance_cycle,
    run_maintenance_task,
    snapshot_platform_metrics,
    snapshot_platform_metrics_task,
    unlock_expired_insurance_deposits,
)
from pytest_mock import MockerFixture
from sqlalchemy import select


@pytest.mark.anyio
async def test_reset_daily_bank_limits(test_db: TestDbSession) -> None:
    session = test_db.async_session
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
async def test_unlock_expired_insurance_deposits(test_db: TestDbSession) -> None:
    session = test_db.async_session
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
async def test_cleanup_old_cancellations(test_db: TestDbSession) -> None:
    session = test_db.async_session
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)

    trader = Trader(id=uuid4(), name="Trader Canceller", api_key="t-cancel")
    merchant = Merchant(
        id=uuid4(), name="M-Cancel", api_key="m-cancel-key", api_secret="m-cancel-sec"
    )
    session.add(trader)
    session.add(merchant)
    await session.commit()

    order = make_order(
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
async def test_offline_depleted_traders(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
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
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    factory = test_db.session_factory
    mocker.patch("p2p_api.tasks.maintenance.get_session_factory", return_value=factory)
    mocker.patch(
        "p2p_api.tasks.maintenance.refresh_exchange_rate_cache",
        return_value=Decimal("95.000000"),
    )

    summary = await run_maintenance_cycle()
    assert "daily_limits_reset" in summary
    assert "insurance_unlocked" in summary
    assert "cancellations_cleaned" in summary
    assert "stale_withdrawals" in summary

    task_summary = run_maintenance_task()
    assert task_summary == summary

    cached_rate_str = refresh_rate_cache_task()
    assert cached_rate_str == "95.000000"


@pytest.mark.anyio
async def test_prune_old_webhook_deliveries(test_db: TestDbSession) -> None:
    session = test_db.async_session
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    order_id = uuid4()

    old_success = WebhookDelivery(
        id=uuid4(),
        order_id=order_id,
        event_id="evt-old",
        event_type="order.status_changed",
        status="paid",
        webhook_url="https://merchant.example/webhook",
        response_status_code=200,
        attempt=1,
        is_success=True,
        created_at=now - timedelta(days=20),
    )
    recent_success = WebhookDelivery(
        id=uuid4(),
        order_id=order_id,
        event_id="evt-recent",
        event_type="order.status_changed",
        status="paid",
        webhook_url="https://merchant.example/webhook",
        response_status_code=200,
        attempt=1,
        is_success=True,
        created_at=now - timedelta(days=2),
    )
    old_failure = WebhookDelivery(
        id=uuid4(),
        order_id=order_id,
        event_id="evt-fail",
        event_type="order.status_changed",
        status="paid",
        webhook_url="https://merchant.example/webhook",
        response_status_code=500,
        attempt=1,
        is_success=False,
        created_at=now - timedelta(days=20),
    )
    session.add(old_success)
    session.add(recent_success)
    session.add(old_failure)
    await session.commit()

    pruned = await prune_old_webhook_deliveries(
        session,
        max_age_days=14,
        now=now,  # type: ignore[arg-type]
    )
    assert pruned == 1

    remaining = list((await session.execute(select(WebhookDelivery))).scalars().all())
    remaining_ids = {d.id for d in remaining}
    assert old_success.id not in remaining_ids
    assert recent_success.id in remaining_ids
    assert old_failure.id in remaining_ids


@pytest.mark.anyio
async def test_snapshot_platform_metrics(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    factory = test_db.session_factory
    mocker.patch("p2p_api.tasks.maintenance.get_session_factory", return_value=factory)
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)

    summary = await snapshot_platform_metrics(
        session,
        redis_client=fake_redis,  # type: ignore[arg-type]
    )
    assert "paid_orders_count" in summary
    assert "total_volume_rub" in summary
    assert "total_platform_fees_usdt" in summary

    cached = await fake_redis.get(PLATFORM_METRICS_CACHE_KEY)
    assert cached is not None
    assert "paid_orders_count" in str(cached)

    # Test Celery task wrapper with patched redis
    mocker.patch("p2p_api.tasks.maintenance.get_redis_client", return_value=fake_redis)
    task_result = snapshot_platform_metrics_task()
    assert "paid_orders_count" in task_result


@pytest.mark.anyio
async def test_monitor_stale_withdrawals(test_db: TestDbSession) -> None:
    session = test_db.async_session
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    trader_id = uuid4()

    w_stale = Withdrawal(
        id=uuid4(),
        owner_type=OwnerType.TRADER.value,
        owner_id=trader_id,
        target_address="TRX-ADDR-STALE-1",
        amount_usdt=Decimal("100.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.PENDING.value,
        created_at=now - timedelta(hours=26),
    )
    w_fresh = Withdrawal(
        id=uuid4(),
        owner_type=OwnerType.TRADER.value,
        owner_id=trader_id,
        target_address="TRX-ADDR-FRESH-1",
        amount_usdt=Decimal("50.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.PENDING.value,
        created_at=now - timedelta(hours=2),
    )
    w_completed = Withdrawal(
        id=uuid4(),
        owner_type=OwnerType.TRADER.value,
        owner_id=trader_id,
        target_address="TRX-ADDR-DONE-1",
        amount_usdt=Decimal("75.000000"),
        network_fee_usdt=Decimal("1.500000"),
        status=WithdrawalStatus.COMPLETED.value,
        created_at=now - timedelta(hours=30),
    )
    session.add(w_stale)
    session.add(w_fresh)
    session.add(w_completed)
    await session.commit()

    stale_count = await monitor_stale_withdrawals(
        session,
        max_pending_hours=24,
        now=now,  # type: ignore[arg-type]
    )
    assert stale_count == 1
