"""Dollar View setting in the profile (F06).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-03

Additive: one boolean column, ``profile_settings.dollar_view``, ``NOT NULL`` with the
server default false, so every existing row reads false on SQLite and on PostgreSQL 16
and 17 (on PostgreSQL 11 and later a constant default adds the column without rewriting
the table). Nothing else is touched and no data is moved. The value only becomes true
through the profile route while the ``dollar_view`` flag is on.

The downgrade drops the column, which deletes the stored Dollar View choices and nothing
else. Never run it on the preview without a dump (``infrastructure/hostinger/ops.sh``
takes one before every deploy; ``ACTION=rollback`` never runs a downgrade).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "profile_settings",
        sa.Column("dollar_view", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    with op.batch_alter_table("profile_settings") as batch:
        batch.drop_column("dollar_view")
