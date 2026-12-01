"""Wallet balances, whitelist, TRC-20 withdrawals, and Telegram @send Crypto Pay schemas."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from p2p_api.api.schemas.common import StrictDecimal


class SetupTotpResponse(BaseModel):
    secret: str
    provisioning_uri: str


class Setup2FAResponse(BaseModel):
    secret: str
    provisioning_uri: str


class Enable2FARequest(BaseModel):
    totp_code: str = Field(min_length=6, max_length=6)


class Enable2FAResponse(BaseModel):
    is_2fa_enabled: bool
    message: str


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


class WalletDepositSimulateRequest(BaseModel):
    amount_usdt: StrictDecimal


class WithdrawalConfirmRequest(BaseModel):
    tx_hash: str = Field(min_length=4, max_length=255)


class WithdrawalFailRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=512)
    canceled: bool = False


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
