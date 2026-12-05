"""Entitlement uses (F01, Check My Bet's daily cap).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03

Additive only: one new table, ``entitlement_uses``, with at most one row per account and
capped feature, updated in place. No existing table is touched and no data is moved. The
table starts empty; a row is written only for a caller with a numeric allowance, so
nothing is written while the ``premium_gating`` flag is off.

The downgrade drops the table, which deletes usage counts and nothing else.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "entitlement_uses",
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("feature", sa.String(length=64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.CheckConstraint("used >= 0", name=op.f("ck_entitlement_uses_used_not_negative")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_entitlement_uses_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "feature", name=op.f("pk_entitlement_uses")),
    )


def downgrade() -> None:
    op.drop_table("entitlement_uses")
