"""Add deposit_account_index to users table for deterministic BIP-44 HD Wallet derivation.

Revision ID: 0006_add_user_deposit_account_index
Revises: 0005_add_receipt_content_hash
Create Date: 2026-12-01 10:35:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_add_user_deposit_account_index"
down_revision: str | Sequence[str] | None = "0005_add_receipt_content_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("deposit_account_index", sa.Integer(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_users_deposit_account_index",
        "users",
        ["deposit_account_index"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_users_deposit_account_index", "users", type_="unique")
    op.drop_column("users", "deposit_account_index")
