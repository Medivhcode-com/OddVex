"""Profile settings (P0.4).

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-26

Additive only: one new table, ``profile_settings``, with at most one row per account.
No existing table is touched and no data is moved. The table starts empty; a row is
written the first time a user changes a setting, and only while the ``profile_settings``
flag is on.

Every ``NOT NULL`` column has a server default except ``books_held``, ``created_at`` and
``updated_at``, which the one writer (``profile/service.py``) always supplies.
``odds_format`` is nullable with no default: null means the user has not chosen a
format, so a row created by another setting does not stand for a choice.

The downgrade drops the table, which deletes the stored profile settings and nothing
else. Never run it on the preview without a dump (``infrastructure/hostinger/ops.sh``
takes one before every deploy).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "profile_settings",
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=8), server_default="unknown", nullable=False),
        sa.Column("books_held", sa.JSON(), nullable=False),
        sa.Column("odds_format", sa.String(length=24), nullable=True),
        sa.Column("unit_size", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("display_mode", sa.String(length=16), server_default="standard", nullable=False),
        sa.Column("quiet_user_on", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("quiet_user_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quiet_user_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quiet_plan_on", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("quiet_plan_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quiet_plan_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("plan_mode", sa.String(length=8), server_default="off", nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_settings_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_profile_settings")),
    )


def downgrade() -> None:
    op.drop_table("profile_settings")
