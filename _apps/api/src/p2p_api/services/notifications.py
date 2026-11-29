"""Notification service for trader Telegram alerts and order events ([MVP] §4.2)."""

from __future__ import annotations

import contextlib
import logging
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from p2p_api.core.config import Settings
from p2p_api.db.models import Order, Trader

logger = logging.getLogger(__name__)


def create_aiogram_bot(token: str | None) -> Any:
    """Initialize aiogram Bot instance if token is configured."""
    if not token:
        return None
    try:
        from aiogram import Bot

        return Bot(token=token)
    except Exception:
        return None


async def send_telegram_alert(
    *,
    settings: Settings,
    chat_id: str,
    text: str,
) -> bool:
    """Dispatch a Telegram message via bot API or local mock server."""
    base_url = settings.telegram_api_url.rstrip("/")
    if settings.telegram_bot_token and "api.telegram.org" in base_url:
        bot = create_aiogram_bot(settings.telegram_bot_token)
        if bot is not None:
            try:
                await bot.send_message(chat_id=chat_id, text=text)
                await bot.session.close()
                logger.info(
                    "Telegram notification delivered via aiogram to %s", chat_id
                )
                return True
            except Exception as exc:
                logger.warning("Aiogram delivery failed: %s, falling back to HTTP", exc)
                with contextlib.suppress(Exception):
                    await bot.session.close()

    target_url = (
        f"{base_url}/bot{settings.telegram_bot_token}/sendMessage"
        if settings.telegram_bot_token and "api.telegram.org" in base_url
        else f"{base_url}/sendMessage"
    )
    payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
    try:
        async with httpx.AsyncClient(
            timeout=settings.rate_provider_timeout_seconds
        ) as client:
            resp = await client.post(target_url, json=payload)
            if 200 <= resp.status_code < 300:
                logger.info("Telegram notification delivered to %s", chat_id)
                return True
            logger.warning(
                "Telegram notification failed with HTTP %s", resp.status_code
            )
            return False
    except Exception as exc:
        logger.warning("Failed to send Telegram notification to %s: %s", chat_id, exc)
        return False


async def notify_online_traders_pool_order(
    session: AsyncSession,
    *,
    settings: Settings,
    order: Order,
) -> int:
    """Notify online traders with Telegram connected about a new matching order in pool."""
    stmt = select(Trader).where(
        Trader.is_online.is_(True),
        Trader.is_banned.is_(False),
        Trader.telegram_chat_id.is_not(None),
        Trader.min_order_rub <= order.amount_rub,
        Trader.max_order_rub >= order.amount_rub,
    )
    traders = list((await session.execute(stmt)).scalars().all())
    sent = 0
    message = (
        f"Новая заявка в стакане!\n"
        f"Сумма: {order.amount_rub:.2f} ₽ ({order.amount_usdt:.6f} USDT)\n"
        f"Курс: {order.rate_locked:.6f} RUB/USDT\n"
        f"ID: {order.id}"
    )
    for trader in traders:
        if trader.telegram_chat_id:
            ok = await send_telegram_alert(
                settings=settings,
                chat_id=trader.telegram_chat_id,
                text=message,
            )
            if ok:
                sent += 1
    return sent


async def notify_trader_order_status(
    session: AsyncSession,
    *,
    settings: Settings,
    trader_id: UUID,
    order_id: UUID,
    status_text: str,
) -> bool:
    """Notify the assigned trader about an order status change."""
    trader = (
        await session.execute(select(Trader).where(Trader.id == trader_id))
    ).scalar_one_or_none()
    if not trader or not trader.telegram_chat_id:
        return False
    msg = f"Статус ордера {order_id} изменился: {status_text}"
    return await send_telegram_alert(
        settings=settings,
        chat_id=trader.telegram_chat_id,
        text=msg,
    )
