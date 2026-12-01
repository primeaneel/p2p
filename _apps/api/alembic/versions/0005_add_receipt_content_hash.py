"""Add content_hash to receipts table for duplicate protection.

Revision ID: 0005_add_receipt_content_hash
Revises: 0004_mvp_users_table_and_order_user_id
Create Date: 2026-12-01 00:15:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_add_receipt_content_hash"
down_revision: str | Sequence[str] | None = "0004_mvp_users_table_and_order_user_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "receipts",
        sa.Column("content_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_receipts_content_hash"),
        "receipts",
        ["content_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_receipts_content_hash"), table_name="receipts")
    op.drop_column("receipts", "content_hash")
