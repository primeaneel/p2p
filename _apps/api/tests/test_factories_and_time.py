"""Tests for Polyfactory test model generation and time-machine temporal manipulation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import time_machine
from polyfactory.factories.pydantic_factory import ModelFactory
from pydantic import BaseModel, Field


class OrderDraft(BaseModel):
    order_id: UUID
    merchant_id: UUID
    amount_rub: Decimal = Field(ge=Decimal("10.00"))
    amount_usdt: Decimal = Field(ge=Decimal("0.100000"))
    rate_locked: Decimal
    is_active: bool = True


class OrderDraftFactory(ModelFactory[OrderDraft]):
    __model__ = OrderDraft


def test_polyfactory_order_generation() -> None:
    """Verify polyfactory dynamically produces compliant Pydantic test models."""
    draft = OrderDraftFactory.build(
        amount_rub=Decimal("7500.00"),
        amount_usdt=Decimal("81.081081"),
        rate_locked=Decimal("92.500000"),
        is_active=True,
    )
    assert isinstance(draft.order_id, UUID)
    assert draft.amount_rub == Decimal("7500.00")
    assert draft.amount_usdt == Decimal("81.081081")
    assert draft.rate_locked == Decimal("92.500000")
    assert draft.is_active is True


def test_time_machine_travel_and_expiration() -> None:
    """Verify time-machine travels forward in time to trigger order SLA expiration."""
    initial_time = datetime(2026, 11, 28, 12, 0, 0, tzinfo=UTC)
    order_expires_at = initial_time + timedelta(minutes=10)

    with time_machine.travel(initial_time):
        current_now = datetime.now(UTC)
        assert current_now < order_expires_at
        assert (order_expires_at - current_now).total_seconds() == 600

    with time_machine.travel(initial_time + timedelta(minutes=11)):
        expired_now = datetime.now(UTC)
        assert expired_now > order_expires_at
        assert (expired_now - order_expires_at).total_seconds() == 60
