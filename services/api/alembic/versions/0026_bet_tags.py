"""Bet tags (F15).

Revision ID: 0026
Revises: 0023
Create Date: 2026-12-06

Additive only: three new tables, empty at upgrade.

* ``bet_tags``: a user's private labels; ``name_key`` (the folded name) is unique per
  account (``uq_bet_tags_user_name_key``, which also serves lookups by user);
* ``bet_tag_links``: which bet carries which tag, keyed ``(bet_id, tag_id)``;
* ``bet_tag_rules``: bulk rules, their conditions as JSON.

Every foreign key cascades, so deleting a bet, a tag or an account removes what hangs off
it. No existing table is altered and no data is moved. Every ``NOT NULL`` column is
always supplied by its writer (``bettags/``), so no server default is needed.

The downgrade drops the three tables. It is destructive: every tag, link and rule is lost.
Never run it on the preview without a dump (``infrastructure/hostinger/ops.sh`` takes one
before every deploy; ``ACTION=rollback`` never runs a downgrade).

``down_revision`` is the head of the chain F15 was merged onto (F12's 0023; F13 and F14
add no migration).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0023"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "bet_tags",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_key", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_bet_tags_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bet_tags")),
    )
    op.create_index("uq_bet_tags_user_name_key", "bet_tags", ["user_id", "name_key"], unique=True)
    op.create_table(
        "bet_tag_links",
        sa.Column("bet_id", sa.String(length=32), nullable=False),
        sa.Column("tag_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("via", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["bet_id"],
            ["bets.id"],
            name=op.f("fk_bet_tag_links_bet_id_bets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["bet_tags.id"],
            name=op.f("fk_bet_tag_links_tag_id_bet_tags"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_bet_tag_links_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("bet_id", "tag_id", name=op.f("pk_bet_tag_links")),
    )
    op.create_index(op.f("ix_bet_tag_links_tag_id"), "bet_tag_links", ["tag_id"], unique=False)
    op.create_index(op.f("ix_bet_tag_links_user_id"), "bet_tag_links", ["user_id"], unique=False)
    op.create_table(
        "bet_tag_rules",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("tag_id", sa.String(length=32), nullable=False),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tag_id"],
            ["bet_tags.id"],
            name=op.f("fk_bet_tag_rules_tag_id_bet_tags"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_bet_tag_rules_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bet_tag_rules")),
    )
    op.create_index(op.f("ix_bet_tag_rules_tag_id"), "bet_tag_rules", ["tag_id"], unique=False)
    op.create_index(op.f("ix_bet_tag_rules_user_id"), "bet_tag_rules", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_bet_tag_rules_user_id"), table_name="bet_tag_rules")
    op.drop_index(op.f("ix_bet_tag_rules_tag_id"), table_name="bet_tag_rules")
    op.drop_table("bet_tag_rules")
    op.drop_index(op.f("ix_bet_tag_links_user_id"), table_name="bet_tag_links")
    op.drop_index(op.f("ix_bet_tag_links_tag_id"), table_name="bet_tag_links")
    op.drop_table("bet_tag_links")
    op.drop_index("uq_bet_tags_user_name_key", table_name="bet_tags")
    op.drop_table("bet_tags")
