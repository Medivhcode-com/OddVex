"""Records of stored bet numbers, for calculation provenance (P0.2).

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-28

Additive only: two new nullable JSON columns on ``bets``, ``price_record`` and
``settle_record``. Each holds the record of the computation that wrote the bet's price
(when priced from its legs) or its payout and profit: method, version, computation time,
inputs and outputs. No default, index or constraint; existing rows keep NULL and nothing is
backfilled. On PostgreSQL a catalogue change with no table rewrite; on SQLite a native
``ALTER TABLE``. The downgrade drops exactly these two columns, and with them the records.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Plain ADD COLUMN, not batch mode: SQLite's batch mode rebuilds the table, and dropping
    # the old table with foreign keys on would cascade-delete its legs (as 0006 notes).
    op.add_column("bets", sa.Column("price_record", sa.JSON(), nullable=True))
    op.add_column("bets", sa.Column("settle_record", sa.JSON(), nullable=True))


def downgrade() -> None:
    # Plain DROP COLUMN (SQLite 3.35+, which Python 3.13 ships), as 0006.
    op.drop_column("bets", "settle_record")
    op.drop_column("bets", "price_record")
