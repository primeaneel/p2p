"""Tests for webhook delivery, Celery notifications, broker health, and failure signals."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from conftest import TestDbSession, make_order
from p2p_api.core.config import Settings
from p2p_api.db.models import (
    Merchant,
    OrderStatus,
    Trader,
    WebhookDelivery,
)
from p2p_api.tasks.celery_app import _on_task_failure, check_celery_broker_health
from p2p_api.tasks.notifications import (
    broadcast_pool_order_notification,
    dispatch_telegram_notification,
    enqueue_pool_order_notification,
    enqueue_telegram_notification,
)
from p2p_api.tasks.webhooks import (
    deliver_order_webhook,
    enqueue_order_webhook,
    record_webhook_delivery_async,
    redeliver_order_webhook_async,
    redeliver_order_webhook_task,
)
from pytest_mock import MockerFixture
from sqlalchemy import select


def test_deliver_order_webhook_success_and_failure(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    factory = test_db.session_factory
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

    deliveries = test_db.sync_session.execute(select(WebhookDelivery)).scalars().all()
    assert len(deliveries) >= 1
    assert deliveries[0].is_success is True
    assert deliveries[0].response_status_code == 200

    # Failure case with retries exhausted via Celery apply
    mock_error_resp = httpx.Response(500, json={"error": "failed"})
    mocker.patch.object(httpx.Client, "post", return_value=mock_error_resp)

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
async def test_redeliver_order_webhook(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    session = test_db.async_session
    factory = test_db.session_factory
    mocker.patch("p2p_api.tasks.webhooks.get_session_factory", return_value=factory)
    mock_delay = mocker.patch.object(deliver_order_webhook, "delay")

    merchant = Merchant(
        id=uuid4(), name="M-Redeliver", api_key="m-redel", api_secret="m-redel-sec"
    )
    session.add(merchant)
    await session.commit()

    order = make_order(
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


def test_celery_task_failure_signal() -> None:
    _on_task_failure(
        task_id="t-fail-1",
        exception=RuntimeError("sample crash"),
        sender=type("MockTask", (), {"name": "sample_task"})(),
    )


def test_broadcast_pool_order_notification(
    test_db: TestDbSession,
    mocker: MockerFixture,
) -> None:
    factory = test_db.session_factory
    mocker.patch(
        "p2p_api.tasks.notifications.get_session_factory", return_value=factory
    )
    mocker.patch(
        "p2p_api.services.notifications.send_telegram_alert", return_value=True
    )

    merchant = Merchant(
        id=uuid4(), name="M-Pool", api_key="m-p-key", api_secret="m-p-sec"
    )
    trader = Trader(
        id=uuid4(),
        name="T-Pool",
        api_key="t-p-key",
        is_online=True,
        telegram_chat_id="tg-pool-trader",
    )
    test_db.sync_session.add(merchant)
    test_db.sync_session.add(trader)
    test_db.sync_session.commit()

    order = make_order(
        merchant_id=merchant.id,
        merchant_order_id="m-pool-1",
        status=OrderStatus.CREATED.value,
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    test_db.sync_session.add(order)
    test_db.sync_session.commit()

    count = broadcast_pool_order_notification(order_id=str(order.id))
    assert count == 1

    # Missing order handling
    count_missing = broadcast_pool_order_notification(order_id=str(uuid4()))
    assert count_missing == 0


def test_enqueue_pool_order_notification(mocker: MockerFixture) -> None:
    mock_delay = mocker.patch.object(broadcast_pool_order_notification, "delay")
    enqueue_pool_order_notification(order_id="ord-xyz")
    mock_delay.assert_called_once_with(order_id="ord-xyz")


@pytest.mark.anyio
async def test_record_webhook_delivery_async(test_db: TestDbSession) -> None:
    session = test_db.async_session
    order_id = uuid4()
    delivery = await record_webhook_delivery_async(
        session,
        order_id=order_id,
        event_id="evt-async-1",
        event_type="order.status_changed",
        status="paid",
        webhook_url="https://merchant.example/async",
        response_status_code=200,
        attempt=1,
        is_success=True,
        error_message=None,
    )
    assert delivery.id is not None
    assert delivery.order_id == order_id
    assert delivery.is_success is True
