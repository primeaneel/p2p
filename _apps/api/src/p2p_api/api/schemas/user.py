"""User C2B QR payment quotes, orders, and dispute messaging schemas."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from p2p_api.api.schemas.common import StrictAmountRub


class EstimateOrderRequest(BaseModel):
    amount_rub: StrictAmountRub


class EstimateOrderResponse(BaseModel):
    amount_rub: str
    rate_locked: str
    order_usdt: str
    service_fee_usdt: str
    total_user_usdt: str
    expires_in_seconds: int = 900


class CreateUserOrderRequest(BaseModel):
    qr_payload: str = Field(min_length=5, max_length=4096)
    amount_rub: StrictAmountRub


class UserOrderDetailResponse(BaseModel):
    order_id: UUID
    status: str
    amount_rub: str
    rate_locked: str
    amount_usdt: str
    service_fee_usdt: str
    total_user_usdt: str
    qr_payload: str
    receipt_url: str | None = None
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class UserOrderCancelResponse(BaseModel):
    order_id: UUID
    status: str
    message: str


class UserOpenDisputeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=512)


class UserOpenDisputeResponse(BaseModel):
    dispute_id: UUID
    order_id: UUID
    status: str
    message: str


class DisputeMessageCreateRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class DisputeMessageResponse(BaseModel):
    message_id: UUID
    dispute_id: UUID
    sender_type: str
    sender_id: str | None
    message: str
    attachment_storage_key: str | None
    created_at: datetime
