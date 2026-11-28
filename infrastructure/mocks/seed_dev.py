"""Idempotent local development seed script for P2P MVP testing.

Usage (inside _apps/api or api container):
    uv run python ../../infrastructure/mocks/seed_dev.py
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import UUID

from p2p_api.db.models import (
    AccountType,
    Merchant,
    OwnerType,
    Trader,
    TraderBankAccount,
)
from p2p_api.db.session import get_session_factory
from p2p_api.services.finance_ops import deposit_owner_usdt
from sqlalchemy import select

DEV_MERCHANT_ID = UUID("11111111-1111-1111-1111-111111111111")
DEV_TRADER_ID = UUID("22222222-2222-2222-2222-222222222222")


async def seed() -> None:
    """Insert dev merchant, dev trader, initial USDT balances, and bank profile."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        merchant = (
            await session.execute(
                select(Merchant).where(Merchant.id == DEV_MERCHANT_ID)
            )
        ).scalar_one_or_none()
        if merchant is None:
            session.add(
                Merchant(
                    id=DEV_MERCHANT_ID,
                    name="Dev Merchant",
                    api_key="pk_dev_merchant",
                    api_secret="sk_dev_merchant_secret",
                    fee_rate=Decimal("0.020000"),
                    is_active=True,
                )
            )

        trader = (
            await session.execute(select(Trader).where(Trader.id == DEV_TRADER_ID))
        ).scalar_one_or_none()
        if trader is None:
            session.add(
                Trader(
                    id=DEV_TRADER_ID,
                    name="Dev Trader Starter",
                    api_key="tk_dev_trader",
                    is_online=True,
                    spread_rate=Decimal("0.015000"),
                )
            )
            await session.flush()
            session.add(
                TraderBankAccount(
                    trader_id=DEV_TRADER_ID,
                    bank_name="Tinkoff",
                    account_label="*4242",
                    daily_limit_rub=Decimal("150000.00"),
                    daily_used_rub=Decimal("0.00"),
                    is_active=True,
                )
            )

        await session.commit()

        await deposit_owner_usdt(
            session,
            owner_type=OwnerType.TRADER,
            owner_id=DEV_TRADER_ID,
            amount_usdt=Decimal("1000.000000"),
            account_type=AccountType.TRADER_AVAILABLE,
            idempotency_key="seed:dev-trader:available:1000",
        )
        await deposit_owner_usdt(
            session,
            owner_type=OwnerType.TRADER,
            owner_id=DEV_TRADER_ID,
            amount_usdt=Decimal("200.000000"),
            account_type=AccountType.TRADER_INSURANCE,
            idempotency_key="seed:dev-trader:insurance:200",
        )

    print("Seeded local dev credentials:")
    print("  Merchant X-Api-Key:    pk_dev_merchant")
    print("  Merchant API Secret:   sk_dev_merchant_secret")
    print("  Trader X-Trader-Key:   tk_dev_trader")
    print("  Mock Webhook URL:      http://mock-services:8090/v1/webhooks/p2p")


if __name__ == "__main__":
    asyncio.run(seed())
