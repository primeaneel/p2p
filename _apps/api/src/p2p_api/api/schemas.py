"""Pydantic v2 request and response schemas enforcing string-encoded monetary amounts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from p2p_domain.enums import AccountType, DisputeVerdict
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
StrictDecimal = Annotated[Decimal, BeforeValidator(_parse_strict_decimal_string)]


class ErrorDetail(BaseModel):
    code: str
    message: str
    trace_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    checks: dict[str, str] = Field(default_factory=dict)


class UserResponse(BaseModel):
    id: UUID
    telegram_id: int | None = None
    telegram_username: str | None = None
    role: str = "user"
    is_banned: bool = False


class AuthRegisterRequest(BaseModel):
    init_data: str | None = None
    telegram_id: int | None = None
    telegram_username: str | None = None
    role: str = "user"
    password: str | None = None


class AuthLoginRequest(BaseModel):
    init_data: str | None = None
    telegram_id: int | None = None
    username: str | None = None
    password: str | None = None


class TelegramOAuthRequest(BaseModel):
    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None
    auth_date: int
    hash: str


class Verify2FARequest(BaseModel):
    totp_code: str


class Verify2FAResponse(BaseModel):
    valid: bool


class TokenRequest(BaseModel):
    api_key: str
    password: str = ""


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse | None = None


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


class SetupTotpResponse(BaseModel):
    secret: str
    provisioning_uri: str


class WhitelistAddressRequest(BaseModel):
    address: str = Field(min_length=8, max_length=255)
    totp_code: str = Field(min_length=6, max_length=6)


class WhitelistAddressResponse(BaseModel):
    whitelist_address: str
    whitelist_unlock_at: datetime


class WithdrawalCreateRequest(BaseModel):
    target_address: str = Field(min_length=8, max_length=255)
    amount_usdt: StrictDecimal
    totp_code: str = Field(min_length=6, max_length=6)


class WithdrawalResponse(BaseModel):
    withdrawal_id: UUID
    owner_type: str
    owner_id: UUID
    target_address: str
    amount_usdt: str
    network_fee_usdt: str
    status: str
    tx_hash: str | None
    failure_reason: str | None
    created_at: datetime
    completed_at: datetime | None


class WalletBalanceResponse(BaseModel):
    available_usdt: str
    frozen_usdt: str
    deposit_trc20_address: str | None = None
    is_2fa_enabled: bool = False
    withdrawal_whitelist_address: str | None = None
    whitelist_unlock_at: datetime | None = None


class DepositAddressResponse(BaseModel):
    address: str
    currency: str = "USDT"
    network: str = "TRC20"


class Setup2FAResponse(BaseModel):
    secret: str
    provisioning_uri: str


class Enable2FARequest(BaseModel):
    totp_code: str = Field(min_length=6, max_length=6)


class Enable2FAResponse(BaseModel):
    is_2fa_enabled: bool
    message: str


class WalletWhitelistRequest(BaseModel):
    address: str = Field(min_length=8, max_length=255)
    totp_code: str | None = Field(default=None, min_length=6, max_length=6)


class WalletWhitelistResponse(BaseModel):
    withdrawal_whitelist_address: str
    whitelist_unlock_at: datetime


class WalletWithdrawRequest(BaseModel):
    target_address: str = Field(min_length=8, max_length=255)
    amount_usdt: StrictDecimal
    totp_code: str | None = Field(default=None, min_length=6, max_length=6)


class WalletWithdrawResponse(BaseModel):
    withdrawal_id: UUID
    status: str
    target_address: str
    amount_usdt: str
    network_fee_usdt: str
    created_at: datetime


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


class MaintenanceModeRequest(BaseModel):
    enabled: bool


class MaintenanceModeResponse(BaseModel):
    maintenance_mode: bool


class MerchantFeeRateUpdateRequest(BaseModel):
    fee_rate: StrictDecimal


class TraderDepositRequest(BaseModel):
    amount_usdt: StrictDecimal
    account_type: AccountType = AccountType.TRADER_AVAILABLE
    idempotency_key: str = Field(min_length=1, max_length=128)


class TraderDepositResponse(BaseModel):
    trader_id: UUID
    account_type: str
    balance_usdt: str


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


class WithdrawalConfirmRequest(BaseModel):
    tx_hash: str = Field(min_length=4, max_length=255)


class WithdrawalFailRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=512)
    canceled: bool = False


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


class WalletDepositSimulateRequest(BaseModel):
    amount_usdt: StrictDecimal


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


class TronEnergyStatusResponse(BaseModel):
    hot_wallet_address: str | None
    fee_station_enabled: bool
    provider: str
    energy_limit: int
    energy_used: int
    energy_available: int
    bandwidth_limit: int
    bandwidth_used: int
    bandwidth_available: int
    trx_balance: str
    standard_transfer_energy_needed: int
    new_account_transfer_energy_needed: int
    savings_estimate_standard: dict[str, str]
    savings_estimate_new_account: dict[str, str]


class TronEnergyRentRequest(BaseModel):
    recipient_address: str
    energy_amount: int = Field(default=32000, ge=1000, le=1000000)
    duration_hours: int = Field(default=1, ge=1, le=72)


class TronEnergyRentResponse(BaseModel):
    rental_id: str
    provider: str
    recipient_address: str
    energy_amount: int
    duration_hours: int
    cost_trx: str
    status: str
    tx_hash: str | None = None


class CryptoPayCreateInvoiceRequest(BaseModel):
    amount_usdt: StrictDecimal = Field(gt=Decimal("0.000000"))
    description: str | None = None


class CryptoPayCreateInvoiceResponse(BaseModel):
    invoice_id: int
    pay_url: str
    bot_invoice_url: str
    amount_usdt: str
    asset: str
    status: str
    created_at: datetime | None = None


class CryptoPayPayoutRequest(BaseModel):
    amount_usdt: StrictDecimal = Field(gt=Decimal("0.000000"))
    telegram_id: int | None = None
    totp_code: str | None = None


class CryptoPayPayoutResponse(BaseModel):
    transfer_id: int
    user_id: int
    amount_usdt: str
    asset: str
    status: str
    completed_at: datetime | None = None


class CryptoPayStatusResponse(BaseModel):
    enabled: bool
    bot_username: str
    app_name: str
    balances: list[dict[str, str]]
