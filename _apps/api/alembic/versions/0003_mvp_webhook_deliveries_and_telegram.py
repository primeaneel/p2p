"""Add webhook delivery logs and trader telegram notifications ([MVP] §4.2, §7.1).

Revision ID: 0003_mvp_webhook_deliveries_and_telegram
Revises: 0002_mvp_trader_portal_and_disputes
Create Date: 2026-11-28 01:25:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_mvp_webhook_deliveries_and_telegram"
down_revision: str | Sequence[str] | None = "0002_mvp_trader_portal_and_disputes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "traders",
        sa.Column("telegram_chat_id", sa.String(length=64), nullable=True),
    )

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("webhook_url", sa.String(length=1024), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=True),
        sa.Column("attempt", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "is_success", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_webhook_deliveries_order_id_orders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_webhook_deliveries")),
    )
    op.create_index(
        "ix_webhook_deliveries_order_created",
        "webhook_deliveries",
        ["order_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_webhook_deliveries_order_created", table_name="webhook_deliveries"
    )
    op.drop_table("webhook_deliveries")
    op.drop_column("traders", "telegram_chat_id")
