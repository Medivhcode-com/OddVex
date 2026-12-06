"""Sync and settlement inbox (F02).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-03

Additive only:

* two nullable ``DATE`` columns on ``sync_import_runs``, ``covered_from`` and
  ``covered_to``: the dates an import brought in completely. Existing rows keep NULL and
  nothing is backfilled. Plain ``ADD COLUMN`` (a catalogue change on PostgreSQL, a native
  ``ALTER TABLE`` on SQLite), not batch mode: a batch rebuild on SQLite would drop the old
  table with foreign keys on and cascade-delete its children (as 0006 and 0009 note);
* two new tables, ``sync_source_records`` (what the sync source last said about each
  imported bet) and ``sync_inbox_resolutions`` (every confirmed correction and dismissal,
  with what an undo needs). Both start empty and are written only while the
  ``sync_inbox`` flag is on. ``shown``, ``change`` and ``restore`` are compact UTF-8
  JSON text (``db.models.CompactJSON``), not ``JSON``, so text outside ASCII is not
  stored as 12-byte escapes. Every ``NOT NULL`` column is always supplied by its one
  writer (``inbox/capture.py``, ``inbox/corrections.py``), so no server default is needed.

The downgrade drops both tables and both columns. It is destructive: it deletes the inbox
history, including what is needed to restore a bet removed as a duplicate. Never run it on
the preview without a dump (``infrastructure/hostinger/ops.sh`` takes one before every
deploy; ``ACTION=rollback`` never runs a downgrade).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("sync_import_runs", sa.Column("covered_from", sa.Date(), nullable=True))
    op.add_column("sync_import_runs", sa.Column("covered_to", sa.Date(), nullable=True))
    op.create_table(
        "sync_source_records",
        sa.Column("bet_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("connection_id", sa.String(length=32), nullable=True),
        sa.Column("external_bet_id", sa.String(length=120), nullable=False),
        sa.Column("sportsbook", sa.String(length=80), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_selection", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("result", sa.String(length=16), nullable=True),
        sa.Column("stake", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("payout", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("leg_results", sa.JSON(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["bet_id"],
            ["bets.id"],
            name=op.f("fk_sync_source_records_bet_id_bets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_sync_source_records_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("bet_id", name=op.f("pk_sync_source_records")),
    )
    op.create_index(
        op.f("ix_sync_source_records_user_id"), "sync_source_records", ["user_id"], unique=False
    )
    op.create_table(
        "sync_inbox_resolutions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("exception_id", sa.String(length=48), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("bet_id", sa.String(length=32), nullable=True),
        sa.Column("other_bet_id", sa.String(length=32), nullable=True),
        sa.Column("connection_id", sa.String(length=32), nullable=True),
        sa.Column("shown", sa.Text(), nullable=False),
        sa.Column("change", sa.Text(), nullable=True),
        sa.Column("restore", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reverted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_sync_inbox_resolutions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_inbox_resolutions")),
    )
    op.create_index(
        "ix_sync_inbox_resolutions_user_created",
        "sync_inbox_resolutions",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_sync_inbox_resolutions_user_exception",
        "sync_inbox_resolutions",
        ["user_id", "exception_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sync_inbox_resolutions_user_exception", table_name="sync_inbox_resolutions")
    op.drop_index("ix_sync_inbox_resolutions_user_created", table_name="sync_inbox_resolutions")
    op.drop_table("sync_inbox_resolutions")
    op.drop_index(op.f("ix_sync_source_records_user_id"), table_name="sync_source_records")
    op.drop_table("sync_source_records")
    # Plain DROP COLUMN (SQLite 3.35+, which Python 3.13 ships), as 0006 and 0009.
    op.drop_column("sync_import_runs", "covered_to")
    op.drop_column("sync_import_runs", "covered_from")
