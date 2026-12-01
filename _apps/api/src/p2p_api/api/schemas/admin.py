"""Admin operations schemas: orders, disputes, merchants, traders, settings, energy, pnl."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from p2p_domain.enums import DisputeVerdict
from pydantic import BaseModel, Field

from p2p_api.api.schemas.common import StrictDecimal
from p2p_api.api.schemas.orders import WebhookDeliveryResponse
from p2p_api.api.schemas.trader import ReceiptDetailResponse, TraderBankProfileResponse
from p2p_api.api.schemas.user import DisputeMessageResponse


class AdminOrderDetailResponse(BaseModel):
    order_id: UUID
    user_id: UUID | None = None
    merchant_id: UUID | None = None
    merchant_order_id: str | None = None
    trader_id: UUID | None = None
    status: str
    amount_rub: str
    amount_usdt: str
    rate_locked: str
    platform_fee_usdt: str
    trader_spread_usdt: str
    qr_payload: str
    webhook_url: str | None = None
    accepted_at: datetime | None
    expires_at: datetime
    receipt_url: str | None
    created_at: datetime
    updated_at: datetime


class MaintenanceModeRequest(BaseModel):
    enabled: bool


class MaintenanceModeResponse(BaseModel):
    maintenance_mode: bool


class MerchantFeeRateUpdateRequest(BaseModel):
    fee_rate: StrictDecimal


class DisputeResolveRequest(BaseModel):
    verdict: DisputeVerdict
    actual_rate: StrictDecimal | None = None
    penalty_usdt: StrictDecimal = Decimal("0.000000")


class DisputeSummaryResponse(BaseModel):
    dispute_id: UUID
    order_id: UUID
    opened_by: str
    reason: str
    verdict: str | None
    created_at: datetime
    resolved_at: datetime | None


class AuditLogResponse(BaseModel):
    audit_id: UUID
    actor_type: str
    actor_id: str | None
    action: str
    trace_id: str | None
    order_id: UUID | None
    merchant_id: UUID | None
    trader_id: UUID | None
    payload_sanitized: dict[str, Any]
    created_at: datetime


class DisputeDetailResponse(BaseModel):
    dispute: DisputeSummaryResponse
    order_id: UUID
    order_status: str
    amount_rub: str
    amount_usdt: str
    rate_locked: str
    qr_payload: str
    user_id: UUID | None = None
    merchant_id: UUID | None = None
    trader_id: UUID | None
    receipts: list[ReceiptDetailResponse]
    messages: list[DisputeMessageResponse]
    audit_logs: list[AuditLogResponse]
    webhook_deliveries: list[WebhookDeliveryResponse] = Field(default_factory=list)


class PlatformPnlResponse(BaseModel):
    paid_orders_count: int
    total_volume_rub: str
    total_volume_usdt: str
    total_platform_fees_usdt: str
    total_trader_spreads_usdt: str
    total_withdrawal_fees_usdt: str
    platform_fee_account_balance_usdt: str


class AdminMerchantCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    fee_rate: Decimal = Field(
        default=Decimal("0.020000"), ge=Decimal("0.000000"), le=Decimal("0.500000")
    )
    is_active: bool = True


class AdminMerchantResponse(BaseModel):
    id: UUID
    name: str
    api_key: str
    fee_rate: str
    is_active: bool
    totp_enabled: bool
    created_at: datetime
    api_secret: str | None = None


class AdminMerchantDetailResponse(BaseModel):
    id: UUID
    name: str
    api_key: str
    fee_rate: str
    is_active: bool
    totp_enabled: bool
    available_usdt: str
    frozen_usdt: str
    whitelist_address: str | None = None
    whitelist_unlock_at: datetime | None = None
    created_at: datetime


class AdminMerchantUpdateRequest(BaseModel):
    fee_rate: Decimal | None = Field(
        default=None, ge=Decimal("0.000000"), le=Decimal("0.500000")
    )
    is_active: bool | None = None


class AdminUserDepositRequest(BaseModel):
    amount_usdt: StrictDecimal
    idempotency_key: str = Field(min_length=4, max_length=128)


class AdminUserDepositResponse(BaseModel):
    user_id: UUID
    amount_usdt: str
    new_balance_usdt: str


class AdminMerchantDepositRequest(BaseModel):
    amount_usdt: StrictDecimal
    idempotency_key: str = Field(min_length=4, max_length=128)


class AdminMerchantDepositResponse(BaseModel):
    merchant_id: UUID
    amount_usdt: str
    new_balance_usdt: str


class AdminTraderCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    spread_rate: Decimal = Field(
        default=Decimal("0.015000"), ge=Decimal("0.000000"), le=Decimal("0.500000")
    )
    telegram_chat_id: str | None = Field(default=None, max_length=64)


class AdminTraderResponse(BaseModel):
    id: UUID
    name: str
    api_key: str
    spread_rate: str
    is_online: bool
    is_banned: bool
    telegram_chat_id: str | None = None
    created_at: datetime


class AdminTraderDetailResponse(BaseModel):
    id: UUID
    name: str
    api_key: str
    spread_rate: str
    is_online: bool
    is_banned: bool
    consecutive_skips: int
    telegram_chat_id: str | None = None
    available_usdt: str
    frozen_usdt: str
    insurance_usdt: str
    bank_account: TraderBankProfileResponse | None = None
    created_at: datetime


class AdminSettingsUpdateRequest(BaseModel):
    spread_platform: Decimal | None = Field(
        default=None, ge=Decimal("0.000000"), le=Decimal("50.000000")
    )
    service_fee_rate: Decimal | None = Field(
        default=None, ge=Decimal("0.000000"), le=Decimal("0.500000")
    )
    trader_reward_rate: Decimal | None = Field(
        default=None, ge=Decimal("0.000000"), le=Decimal("0.500000")
    )
    min_order_rub: Decimal | None = Field(
        default=None, ge=Decimal("10.00"), le=Decimal("1000000.00")
    )
    max_order_rub: Decimal | None = Field(
        default=None, ge=Decimal("10.00"), le=Decimal("10000000.00")
    )


class AdminSettingsResponse(BaseModel):
    spread_platform: str
    service_fee_rate: str
    trader_reward_rate: str
    min_order_rub: str
    max_order_rub: str
    min_withdrawal_usdt: str
    network_fee_usdt: str
    trader_min_available_usdt: str
    updated_at: datetime
