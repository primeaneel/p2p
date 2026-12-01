"""B2B Merchant order gateways, QR parsing, and webhooks schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl

from p2p_api.api.schemas.common import StrictAmountRub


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


class ParseQrRequest(BaseModel):
    qr_payload: str = Field(min_length=5, max_length=4096)


class ParseQrResponse(BaseModel):
    qr_payload: str
    qr_hash: str
    amount_rub: str | None = None
    merchant_name: str | None = None
    account_number: str | None = None
    bank_name: str | None = None
    payment_purpose: str | None = None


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


class WebhookDeliveryResponse(BaseModel):
    delivery_id: UUID
    event_id: str
    event_type: str
    status: str
    webhook_url: str
    response_status_code: int | None
    attempt: int
    is_success: bool
    error_message: str | None
    created_at: datetime
