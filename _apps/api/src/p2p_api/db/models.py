"""SQLAlchemy 2.0 ORM models for the P2P Processing Platform ([MVP])."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from p2p_api.db.base import (
    JSONB_VARIANT,
    RATE_NUMERIC,
    RUB_NUMERIC,
    USDT_NUMERIC,
    Base,
    TimestampMixin,
    utcnow,
)


class AccountType(StrEnum):
    TRADER_AVAILABLE = "trader_available"
    TRADER_FROZEN = "trader_frozen"
    TRADER_INSURANCE = "trader_insurance"
    MERCHANT_AVAILABLE = "merchant_available"
    MERCHANT_FROZEN = "merchant_frozen"
    PLATFORM_FEE = "platform_fee"
    EXTERNAL_SETTLEMENT = "external_settlement"


class OwnerType(StrEnum):
    TRADER = "trader"
    MERCHANT = "merchant"
    PLATFORM = "platform"
    EXTERNAL = "external"
    SYSTEM = "system"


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


class Merchant(TimestampMixin, Base):
    """Merchant account integrated via Merchant Gateway API."""

    __tablename__ = "merchants"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    api_secret: Mapped[str] = mapped_column(String(255), nullable=False)
    fee_rate: Mapped[Decimal] = mapped_column(
        RATE_NUMERIC, default=Decimal("0.020000"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    totp_secret: Mapped[str | None] = mapped_column(String(128), nullable=True)
    whitelist_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whitelist_unlock_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Trader(TimestampMixin, Base):
    """Independent trader executing QR payments and earning USDT spread."""

    __tablename__ = "traders"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_online: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    spread_rate: Mapped[Decimal] = mapped_column(
        RATE_NUMERIC, default=Decimal("0.015000"), nullable=False
    )
    consecutive_skips: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    totp_secret: Mapped[str | None] = mapped_column(String(128), nullable=True)
    whitelist_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whitelist_unlock_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Account(TimestampMixin, Base):
    """Segmented ledger account with materialized balance updated strictly via ledger_entries."""

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("account_type", "owner_key", name="uq_accounts_type_owner"),
        CheckConstraint("balance_usdt >= 0", name="ck_accounts_non_negative_balance"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    owner_key: Mapped[str] = mapped_column(String(64), nullable=False)
    balance_usdt: Mapped[Decimal] = mapped_column(
        USDT_NUMERIC, default=Decimal("0.000000"), nullable=False
    )


class LedgerEntry(Base):
    """Append-only double-entry ledger line item (SUM(DEBIT) == SUM(CREDIT) per tx)."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount_usdt > 0", name="ck_ledger_entries_positive_amount"),
        CheckConstraint("direction IN ('DEBIT', 'CREDIT')", name="ck_ledger_direction"),
        Index("ix_ledger_entries_transaction_id", "transaction_id"),
        Index("ix_ledger_entries_reference", "reference_type", "reference_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    transaction_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_usdt: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False)
    reference_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Order(TimestampMixin, Base):
    """QR payment order with locked USDT/RUB exchange rate and finite-state lifecycle."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint(
            "merchant_id",
            "merchant_order_id",
            name="uq_orders_merchant_idempotency",
        ),
        UniqueConstraint("qr_hash", name="uq_orders_qr_hash"),
        Index("ix_orders_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    merchant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("merchants.id"), nullable=False
    )
    merchant_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    trader_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("traders.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default=OrderStatus.CREATED.value, nullable=False
    )
    amount_rub: Mapped[Decimal] = mapped_column(RUB_NUMERIC, nullable=False)
    rate_locked: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    amount_usdt: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    platform_fee_usdt: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    trader_spread_usdt: Mapped[Decimal] = mapped_column(
        USDT_NUMERIC, default=Decimal("0.000000"), nullable=False
    )
    qr_payload: Mapped[str] = mapped_column(Text, nullable=False)
    qr_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    qr_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    webhook_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    receipt_buffer_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    on_hold_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Receipt(Base):
    """Uploaded PDF payment confirmation linked to an order."""

    __tablename__ = "receipts"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), nullable=False, index=True
    )
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    pdf_producer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pdf_creator: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parsed_amount_rub: Mapped[Decimal | None] = mapped_column(
        RUB_NUMERIC, nullable=True
    )
    parsed_paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), default=ReceiptVerificationStatus.PENDING.value, nullable=False
    )
    failure_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Dispute(Base):
    """Dispute / appeal record opened for an order."""

    __tablename__ = "disputes"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), nullable=False, unique=True
    )
    opened_by: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actual_rate: Mapped[Decimal | None] = mapped_column(USDT_NUMERIC, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Withdrawal(TimestampMixin, Base):
    """USDT withdrawal request with network fee and whitelist/2FA controls."""

    __tablename__ = "withdrawals"
    __table_args__ = (
        CheckConstraint("amount_usdt > 0", name="ck_withdrawals_positive_amount"),
        CheckConstraint(
            "amount_usdt > network_fee_usdt",
            name="ck_withdrawals_exceeds_network_fee",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_address: Mapped[str] = mapped_column(String(255), nullable=False)
    amount_usdt: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    network_fee_usdt: Mapped[Decimal] = mapped_column(USDT_NUMERIC, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=WithdrawalStatus.PENDING.value, nullable=False
    )


class AuditLog(Base):
    """Append-only audit log for financial, API, and administrative events."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_trace_id", "trace_id"),
        Index("ix_audit_logs_order_id", "order_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    order_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    merchant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    trader_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    payload_sanitized: Mapped[dict[str, Any]] = mapped_column(
        JSONB_VARIANT, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
