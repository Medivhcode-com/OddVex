"""Records pack statements (F05).

Revision ID: 0016
Revises: 0013
Create Date: 2026-12-03

Additive only: two new tables, ``records_statements`` and ``records_statement_rows``.
No existing table is touched and no data is moved. Both start empty; rows are written
only by ``POST /v1/records/statements`` while the ``records_pack`` flag is on.

The downgrade drops both tables, which deletes every imported statement and nothing
else. Never run it on the preview without a dump (``infrastructure/hostinger/ops.sh``
takes one before every deploy).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "records_statements",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("sportsbook", sa.String(length=80), nullable=True),
        sa.Column("books", sa.JSON(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_records_statements_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_records_statements")),
    )
    op.create_index(
        op.f("ix_records_statements_user_id"), "records_statements", ["user_id"], unique=False
    )
    op.create_table(
        "records_statement_rows",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("statement_id", sa.String(length=32), nullable=False),
        sa.Column("book", sa.Integer(), nullable=False),
        sa.Column("settled_on", sa.Date(), nullable=False),
        sa.Column("profit", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("stake", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("payout", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.ForeignKeyConstraint(
            ["statement_id"],
            ["records_statements.id"],
            name=op.f("fk_records_statement_rows_statement_id_records_statements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_records_statement_rows")),
    )
    op.create_index(
        op.f("ix_records_statement_rows_statement_id"),
        "records_statement_rows",
        ["statement_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_records_statement_rows_statement_id"), table_name="records_statement_rows"
    )
    op.drop_table("records_statement_rows")
    op.drop_index(op.f("ix_records_statements_user_id"), table_name="records_statements")
    op.drop_table("records_statements")
