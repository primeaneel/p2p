"""Unit tests for Telegram notification service ([MVP] §4.2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from p2p_api.core.config import Settings
from p2p_api.db.base import Base
from p2p_api.db.models import Order, OrderStatus, Trader
from p2p_api.services.notifications import (
    notify_online_traders_pool_order,
    notify_trader_order_status,
    send_telegram_alert,
)
from pytest_mock import MockerFixture
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


class _AsyncSessionAdapter:
    def __init__(self, sync_session: Session) -> None:
        self._sync = sync_session

    async def execute(
        self, statement: object, *args: object, **kwargs: object
    ) -> object:
        return self._sync.execute(statement, *args, **kwargs)


@pytest.mark.anyio
async def test_send_telegram_alert_success_and_failure(mocker: MockerFixture) -> None:
    settings = Settings(
        telegram_api_url="http://mock-tg:8088/v1/telegram",
        telegram_bot_token=None,
    )

    async def _mock_post_success(
        _self: object, url: str, json: dict[str, str] | None = None
    ) -> httpx.Response:
        del url, json
        return httpx.Response(200, json={"ok": True})

    mocker.patch.object(httpx.AsyncClient, "post", new=_mock_post_success)
    assert (
        await send_telegram_alert(
            settings=settings, chat_id="12345", text="Order pool alert"
        )
        is True
    )

    async def _mock_post_error(
        _self: object, url: str, json: dict[str, str] | None = None
    ) -> httpx.Response:
        del url, json
        return httpx.Response(500, json={"error": "server error"})

    mocker.patch.object(httpx.AsyncClient, "post", new=_mock_post_error)
    assert (
        await send_telegram_alert(
            settings=settings, chat_id="12345", text="Order pool alert"
        )
        is False
    )


@pytest.mark.anyio
async def test_notify_traders_pool_and_status(mocker: MockerFixture) -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    sync_session = factory()
    async_session = _AsyncSessionAdapter(sync_session)

    trader_online = Trader(
        id=uuid4(),
        name="T1",
        api_key="tk1",
        is_online=True,
        is_banned=False,
        telegram_chat_id="chat_1",
        min_order_rub=Decimal("1000.00"),
        max_order_rub=Decimal("15000.00"),
    )
    trader_no_tg = Trader(
        id=uuid4(),
        name="T2",
        api_key="tk2",
        is_online=True,
        is_banned=False,
        telegram_chat_id=None,
    )
    trader_offline = Trader(
        id=uuid4(),
        name="T3",
        api_key="tk3",
        is_online=False,
        is_banned=False,
        telegram_chat_id="chat_3",
    )
    sync_session.add_all([trader_online, trader_no_tg, trader_offline])
    sync_session.commit()

    order = Order(
        id=uuid4(),
        merchant_id=uuid4(),
        merchant_order_id="m-tg-1",
        status=OrderStatus.CREATED.value,
        amount_rub=Decimal("5000.00"),
        rate_locked=Decimal("90.000000"),
        amount_usdt=Decimal("55.555556"),
        platform_fee_usdt=Decimal("1.111111"),
        trader_spread_usdt=Decimal("0.833333"),
        qr_payload="https://qr.nspk.ru/AD1",
        qr_hash="hash1",
        webhook_url="https://m.com/wh",
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    sync_session.add(order)
    sync_session.commit()

    captured_chats: list[str] = []

    async def _mock_alert(*, settings: Settings, chat_id: str, text: str) -> bool:
        del settings, text
        captured_chats.append(chat_id)
        return True

    mocker.patch(
        "p2p_api.services.notifications.send_telegram_alert",
        side_effect=_mock_alert,
    )
    settings = Settings()

    # Broadcast to pool
    sent_count = await notify_online_traders_pool_order(
        async_session,
        settings=settings,
        order=order,  # type: ignore[arg-type]
    )
    assert sent_count == 1
    assert captured_chats == ["chat_1"]

    # Status notification for assigned trader
    ok = await notify_trader_order_status(
        async_session,  # type: ignore[arg-type]
        settings=settings,
        trader_id=trader_online.id,
        order_id=order.id,
        status_text="Order in progress",
    )
    assert ok is True
    assert captured_chats[-1] == "chat_1"

    # Status notification for trader without telegram
    ok_no_tg = await notify_trader_order_status(
        async_session,  # type: ignore[arg-type]
        settings=settings,
        trader_id=trader_no_tg.id,
        order_id=order.id,
        status_text="Order in progress",
    )
    assert ok_no_tg is False
