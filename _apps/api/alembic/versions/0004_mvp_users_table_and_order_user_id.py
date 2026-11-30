"""Add users table and link orders to users ([MVP] §1.1).

Revision ID: 0004_mvp_users_table_and_order_user_id
Revises: 0003_mvp_webhook_deliveries_and_telegram
Create Date: 2026-11-29 11:58:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_mvp_users_table_and_order_user_id"
down_revision: str | Sequence[str] | None = "0003_mvp_webhook_deliveries_and_telegram"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("telegram_username", sa.String(length=64), nullable=True),
        sa.Column("role", sa.String(length=32), server_default="user", nullable=False),
        sa.Column("totp_secret", sa.String(length=128), nullable=True),
        sa.Column(
            "is_2fa_enabled", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("is_banned", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column(
            "deposit_trc20_address", sa.String(length=64), unique=True, nullable=True
        ),
        sa.Column("whitelist_address", sa.String(length=255), nullable=True),
        sa.Column("whitelist_unlock_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("telegram_id", name=op.f("uq_users_telegram_id")),
    )
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"])

    op.add_column(
        "orders",
        sa.Column("user_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_orders_user_id_users"),
        "orders",
        "users",
        ["user_id"],
        ["id"],
    )
    op.alter_column("orders", "merchant_id", nullable=True)
    op.alter_column("orders", "merchant_order_id", nullable=True)
    op.alter_column("orders", "webhook_url", nullable=True)


def downgrade() -> None:
    op.alter_column("orders", "webhook_url", nullable=False)
    op.alter_column("orders", "merchant_order_id", nullable=False)
    op.alter_column("orders", "merchant_id", nullable=False)
    op.drop_constraint(op.f("fk_orders_user_id_users"), "orders", type_="foreignkey")
    op.drop_column("orders", "user_id")
    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_table("users")
