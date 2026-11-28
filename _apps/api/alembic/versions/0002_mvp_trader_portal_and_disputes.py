"""Add MVP trader bank profiles, cancellations, dispute messages, and withdrawal tracking.

Revision ID: 0002_mvp_trader_portal_and_disputes
Revises: 0001_initial_schema
Create Date: 2026-11-28 00:48:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_mvp_trader_portal_and_disputes"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("traders", sa.Column("api_key", sa.String(length=128), nullable=True))
    op.add_column(
        "traders",
        sa.Column(
            "min_order_rub",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="1000.00",
        ),
    )
    op.add_column(
        "traders",
        sa.Column(
            "max_order_rub",
            sa.Numeric(precision=18, scale=2),
            nullable=False,
            server_default="15000.00",
        ),
    )
    op.add_column(
        "traders",
        sa.Column("insurance_locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(op.f("uq_traders_api_key"), "traders", ["api_key"])

    op.create_table(
        "trader_bank_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trader_id", sa.Uuid(), nullable=False),
        sa.Column("bank_name", sa.String(length=128), nullable=False),
        sa.Column("account_label", sa.String(length=128), nullable=False),
        sa.Column("daily_limit_rub", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("daily_used_rub", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("daily_reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "daily_limit_rub > 0",
            name=op.f("ck_trader_bank_accounts_ck_trader_bank_positive_daily_limit"),
        ),
        sa.CheckConstraint(
            "daily_used_rub >= 0",
            name=op.f("ck_trader_bank_accounts_ck_trader_bank_non_negative_daily_used"),
        ),
        sa.ForeignKeyConstraint(
            ["trader_id"],
            ["traders.id"],
            name=op.f("fk_trader_bank_accounts_trader_id_traders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trader_bank_accounts")),
    )
    op.create_index(
        "ix_trader_bank_accounts_trader_active",
        "trader_bank_accounts",
        ["trader_id", "is_active"],
    )

    op.create_table(
        "trader_cancellations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trader_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_trader_cancellations_order_id_orders"),
        ),
        sa.ForeignKeyConstraint(
            ["trader_id"],
            ["traders.id"],
            name=op.f("fk_trader_cancellations_trader_id_traders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trader_cancellations")),
    )
    op.create_index(
        "ix_trader_cancellations_trader_created",
        "trader_cancellations",
        ["trader_id", "created_at"],
    )

    op.create_table(
        "dispute_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dispute_id", sa.Uuid(), nullable=False),
        sa.Column("sender_type", sa.String(length=32), nullable=False),
        sa.Column("sender_id", sa.String(length=128), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("attachment_storage_key", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["disputes.id"],
            name=op.f("fk_dispute_messages_dispute_id_disputes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispute_messages")),
    )
    op.create_index(
        "ix_dispute_messages_dispute_created",
        "dispute_messages",
        ["dispute_id", "created_at"],
    )

    op.add_column(
        "withdrawals", sa.Column("tx_hash", sa.String(length=255), nullable=True)
    )
    op.add_column(
        "withdrawals", sa.Column("failure_reason", sa.String(length=512), nullable=True)
    )
    op.add_column(
        "withdrawals",
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_withdrawals_owner_created",
        "withdrawals",
        ["owner_type", "owner_id", "created_at"],
    )

    op.drop_constraint(
        op.f("ck_accounts_ck_accounts_non_negative_balance"),
        "accounts",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_accounts_ck_accounts_non_negative_balance"),
        "accounts",
        "owner_type = 'external' OR balance_usdt >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_accounts_ck_accounts_non_negative_balance"),
        "accounts",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_accounts_ck_accounts_non_negative_balance"),
        "accounts",
        "balance_usdt >= 0",
    )

    op.drop_index("ix_withdrawals_owner_created", table_name="withdrawals")
    op.drop_column("withdrawals", "completed_at")
    op.drop_column("withdrawals", "failure_reason")
    op.drop_column("withdrawals", "tx_hash")

    op.drop_index("ix_dispute_messages_dispute_created", table_name="dispute_messages")
    op.drop_table("dispute_messages")

    op.drop_index(
        "ix_trader_cancellations_trader_created", table_name="trader_cancellations"
    )
    op.drop_table("trader_cancellations")

    op.drop_index(
        "ix_trader_bank_accounts_trader_active", table_name="trader_bank_accounts"
    )
    op.drop_table("trader_bank_accounts")

    op.drop_constraint(op.f("uq_traders_api_key"), "traders", type_="unique")
    op.drop_column("traders", "insurance_locked_until")
    op.drop_column("traders", "max_order_rub")
    op.drop_column("traders", "min_order_rub")
    op.drop_column("traders", "api_key")
