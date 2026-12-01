"""Trader workspace schemas: profiles, shifts, bank accounts, pool, and receipts."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from p2p_domain.enums import AccountType
from pydantic import BaseModel, Field

from p2p_api.api.schemas.common import StrictAmountRub, StrictDecimal


class TraderProfileResponse(BaseModel):
    trader_id: UUID
    name: str
    is_online: bool
    is_banned: bool
    spread_rate: str
    consecutive_skips: int
    min_order_rub: str
    max_order_rub: str
    available_usdt: str
    frozen_usdt: str
    insurance_usdt: str
    insurance_locked_until: datetime | None
    telegram_chat_id: str | None = None


class TraderTelegramLinkRequest(BaseModel):
    telegram_chat_id: str | None = Field(default=None, max_length=64)


class TraderShiftRequest(BaseModel):
    is_online: bool
    min_order_rub: StrictAmountRub | None = None
    max_order_rub: StrictAmountRub | None = None


class TraderBankProfileRequest(BaseModel):
    bank_name: str = Field(min_length=1, max_length=128)
    account_label: str = Field(min_length=1, max_length=128)
    daily_limit_rub: StrictAmountRub


class TraderBankProfileResponse(BaseModel):
    bank_account_id: UUID
    bank_name: str
    account_label: str
    daily_limit_rub: str
    daily_used_rub: str
    is_active: bool


class TraderOrderSummaryResponse(BaseModel):
    order_id: UUID
    status: str
    amount_rub: str
    amount_usdt: str
    rate_locked: str
    trader_spread_usdt: str
    qr_payload: str
    accepted_at: datetime | None
    expires_at: datetime
    receipt_buffer_until: datetime | None


class TraderOrderQrResponse(BaseModel):
    order_id: UUID
    qr_payload: str
    deep_link: str
    amount_rub: str
    expires_at: datetime


class ReceiptSubmitResponse(BaseModel):
    order_id: UUID
    order_status: str
    receipt_id: UUID
    verification_status: str
    failure_reason: str | None


class ReceiptDetailResponse(BaseModel):
    receipt_id: UUID
    mime_type: str
    pdf_producer: str | None
    pdf_creator: str | None
    parsed_amount_rub: str | None
    parsed_paid_at: datetime | None
    verification_status: str
    failure_reason: str | None
    receipt_url: str
    created_at: datetime


class TraderDepositRequest(BaseModel):
    amount_usdt: StrictDecimal
    account_type: AccountType = AccountType.TRADER_AVAILABLE
    idempotency_key: str = Field(min_length=1, max_length=128)


class TraderDepositResponse(BaseModel):
    trader_id: UUID
    account_type: str
    balance_usdt: str
