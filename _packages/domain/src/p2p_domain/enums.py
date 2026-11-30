"""Canonical domain enums shared across services and persistence layers."""

from __future__ import annotations

from enum import StrEnum


class AccountType(StrEnum):
    USER_AVAILABLE = "user_available"
    USER_FROZEN = "user_frozen"
    TRADER_AVAILABLE = "trader_available"
    TRADER_FROZEN = "trader_frozen"
    TRADER_INSURANCE = "trader_insurance"
    PLATFORM_ESCROW = "platform_escrow"
    PLATFORM_REVENUE = "platform_revenue"
    PLATFORM_FEE = "platform_fee"
    EXTERNAL_SETTLEMENT = "external_settlement"
    ADJUSTMENT = "adjustment"
    MERCHANT_AVAILABLE = "merchant_available"
    MERCHANT_FROZEN = "merchant_frozen"


class OwnerType(StrEnum):
    USER = "user"
    TRADER = "trader"
    MERCHANT = "merchant"
    PLATFORM = "platform"
    EXTERNAL = "external"
    SYSTEM = "system"


class UserRole(StrEnum):
    USER = "user"
    TRADER = "trader"
    ADMIN = "admin"


class LedgerDirection(StrEnum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class LedgerReferenceType(StrEnum):
    ORDER = "order"
    WITHDRAWAL = "withdrawal"
    DEPOSIT = "deposit"
    DISPUTE = "dispute"
    ADJUSTMENT = "adjustment"


class OrderStatus(StrEnum):
    CREATED = "created"
    PROCESSING = "processing"
    AWAITING_RECEIPT = "awaiting_receipt"
    ON_HOLD = "on_hold"
    PAID = "paid"
    EXPIRED = "expired"
    CANCELED = "canceled"
    DISPUTE = "dispute"


class ReceiptVerificationStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"


class DisputeVerdict(StrEnum):
    RESOLVED_PAID = "Resolved_Paid"
    RESOLVED_FAILED = "Resolved_Failed"
    RESOLVED_PENALTY = "Resolved_Penalty"


class WithdrawalStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
