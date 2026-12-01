"""SQLAlchemy 2.0 ORM models for the P2P Processing Platform."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from p2p_domain.enums import (
    AccountType,
    DisputeVerdict,
    LedgerDirection,
    LedgerReferenceType,
    OrderStatus,
    OwnerType,
    ReceiptVerificationStatus,
    UserRole,
    WithdrawalStatus,
)
from sqlalchemy import (
    BigInteger,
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

__all__ = [
    "Account",
    "AccountType",
    "AuditLog",
    "Dispute",
    "DisputeMessage",
    "DisputeVerdict",
    "LedgerDirection",
    "LedgerEntry",
    "LedgerReferenceType",
    "Merchant",
    "Order",
    "OrderStatus",
    "OwnerType",
    "Receipt",
    "ReceiptVerificationStatus",
    "Trader",
    "TraderBankAccount",
    "TraderCancellation",
    "User",
    "UserRole",
    "Withdrawal",
    "WithdrawalStatus",
]


class User(TimestampMixin, Base):
    """Platform user account supporting roles 'user', 'trader', and 'admin' ([MVP] §1.1)."""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, unique=True, nullable=True
    )
    telegram_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(
        String(32), default=UserRole.USER.value, nullable=False
    )
    totp_secret: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_2fa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    deposit_account_index: Mapped[int | None] = mapped_column(
        Integer, unique=True, nullable=True
    )
    deposit_trc20_address: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True
    )
    whitelist_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whitelist_unlock_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    @property
    def withdrawal_whitelist_address(self) -> str | None:
        return self.whitelist_address

    @withdrawal_whitelist_address.setter
    def withdrawal_whitelist_address(self, value: str | None) -> None:
        self.whitelist_address = value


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
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Trader(TimestampMixin, Base):
    """Independent trader executing QR payments and earning USDT spread."""

    __tablename__ = "traders"

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    is_online: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    spread_rate: Mapped[Decimal] = mapped_column(
        RATE_NUMERIC, default=Decimal("0.015000"), nullable=False
    )
    consecutive_skips: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    min_order_rub: Mapped[Decimal] = mapped_column(
        RUB_NUMERIC, default=Decimal("1000.00"), nullable=False
    )
    max_order_rub: Mapped[Decimal] = mapped_column(
        RUB_NUMERIC, default=Decimal("15000.00"), nullable=False
    )
    insurance_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    totp_secret: Mapped[str | None] = mapped_column(String(128), nullable=True)
    whitelist_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    whitelist_unlock_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TraderBankAccount(TimestampMixin, Base):
    """Trader bank/card profile with daily turnover limit ([MVP] Starter: max 1 active)."""

    __tablename__ = "trader_bank_accounts"
    __table_args__ = (
        CheckConstraint(
            "daily_limit_rub > 0", name="ck_trader_bank_positive_daily_limit"
        ),
        CheckConstraint(
            "daily_used_rub >= 0", name="ck_trader_bank_non_negative_daily_used"
        ),
        Index("ix_trader_bank_accounts_trader_active", "trader_id", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    trader_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("traders.id"), nullable=False
    )
    bank_name: Mapped[str] = mapped_column(String(128), nullable=False)
    account_label: Mapped[str] = mapped_column(String(128), nullable=False)
    daily_limit_rub: Mapped[Decimal] = mapped_column(RUB_NUMERIC, nullable=False)
    daily_used_rub: Mapped[Decimal] = mapped_column(
        RUB_NUMERIC, default=Decimal("0.00"), nullable=False
    )
    daily_reset_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TraderCancellation(Base):
    """Tracks voluntary trader order cancellations to enforce hourly anti-sabotage limits."""

    __tablename__ = "trader_cancellations"
    __table_args__ = (
        Index("ix_trader_cancellations_trader_created", "trader_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    trader_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("traders.id"), nullable=False
    )
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Account(TimestampMixin, Base):
    """Segmented ledger account with materialized balance updated strictly via ledger_entries."""

    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("account_type", "owner_key", name="uq_accounts_type_owner"),
        CheckConstraint(
            "owner_type = 'external' OR balance_usdt >= 0",
            name="ck_accounts_non_negative_balance",
        ),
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
    user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    merchant_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("merchants.id"), nullable=True
    )
    merchant_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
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
    webhook_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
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
    content_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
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


class DisputeMessage(Base):
    """Ticket comment / evidence attachment inside a dispute thread ([MVP])."""

    __tablename__ = "dispute_messages"
    __table_args__ = (
        Index("ix_dispute_messages_dispute_created", "dispute_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    dispute_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("disputes.id"), nullable=False
    )
    sender_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sender_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_storage_key: Mapped[str | None] = mapped_column(
        String(512), nullable=True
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
        Index("ix_withdrawals_owner_created", "owner_type", "owner_id", "created_at"),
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
    tx_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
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


class WebhookDelivery(Base):
    """Tracks asynchronous webhook delivery attempts for merchant order status events ([MVP] §7.1)."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        Index("ix_webhook_deliveries_order_created", "order_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    webhook_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
