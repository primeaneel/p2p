"""Pydantic v2 request and response schemas enforcing string-encoded monetary amounts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, HttpUrl


def _parse_strict_decimal_string(value: Any) -> Decimal:
    """Reject JSON float/bool literals; accept only string or Decimal values."""
    if isinstance(value, bool | float | int):
        raise ValueError("Monetary amount must be provided as a string, not a number")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Monetary amount string cannot be empty")
        try:
            return Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal format") from exc
    raise ValueError("Monetary amount must be a string")


StrictAmountRub = Annotated[Decimal, BeforeValidator(_parse_strict_decimal_string)]


class ErrorDetail(BaseModel):
    code: str
    message: str
    trace_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    checks: dict[str, str] = Field(default_factory=dict)


class CreateOrderRequest(BaseModel):
    merchant_order_id: str = Field(min_length=1, max_length=128)
    amount_rub: StrictAmountRub
    qr_payload: str = Field(min_length=5, max_length=4096)
    webhook_url: HttpUrl


class CreateOrderResponse(BaseModel):
    order_id: UUID
    merchant_order_id: str
    status: str
    amount_rub: str
    amount_usdt: str
    rate_locked: str
    expires_at: datetime


class OrderStatusResponse(BaseModel):
    order_id: UUID
    merchant_order_id: str
    status: str
    amount_rub: str
    amount_usdt: str
    rate_locked: str
    receipt_url: str | None
    updated_at: datetime


class OpenDisputeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=512)
    evidence_url: HttpUrl | None = None
    comment: str | None = Field(default=None, max_length=2000)


class OpenDisputeResponse(BaseModel):
    dispute_id: UUID
    order_id: UUID
    status: str
    reason: str
    evidence_url: str | None
    created_at: datetime
