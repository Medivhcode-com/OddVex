"""Entitlement keys (P0.3): grants, organisations and organisation keys.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-28

Additive only: three new tables, ``organizations``, ``organization_keys`` and
``entitlement_grants``, with their indexes. No existing table is touched, so existing
rows cannot be affected. The tables start empty, and nothing reads them while the
``entitlement_keys`` flag is off.

The downgrade drops the three tables, which deletes grants, organisations and their keys
and nothing else.

``down_revision`` names 0008, the newest migration on the branch this was built from; the
coordinator re-points it when the items between are merged.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("name_key", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint("name_key", name=op.f("uq_organizations_name_key")),
    )

    op.create_table(
        "organization_keys",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("organization_id", sa.String(length=32), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_organization_keys_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_keys")),
    )
    op.create_index(
        op.f("ix_organization_keys_organization_id"), "organization_keys", ["organization_id"]
    )

    op.create_table(
        "entitlement_grants",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=True),
        sa.Column("organization_id", sa.String(length=32), nullable=True),
        sa.Column("key", sa.String(length=16), nullable=False),
        sa.Column("league", sa.String(length=32), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.String(length=32), nullable=True),
        sa.CheckConstraint(
            "(user_id IS NULL) <> (organization_id IS NULL)",
            name=op.f("ck_entitlement_grants_one_holder"),
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at > starts_at",
            name=op.f("ck_entitlement_grants_ends_after_start"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_entitlement_grants_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_entitlement_grants_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entitlement_grants")),
    )
    op.create_index(op.f("ix_entitlement_grants_user_id"), "entitlement_grants", ["user_id"])
    op.create_index(
        op.f("ix_entitlement_grants_organization_id"), "entitlement_grants", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_entitlement_grants_organization_id"), table_name="entitlement_grants")
    op.drop_index(op.f("ix_entitlement_grants_user_id"), table_name="entitlement_grants")
    op.drop_table("entitlement_grants")
    op.drop_index(op.f("ix_organization_keys_organization_id"), table_name="organization_keys")
    op.drop_table("organization_keys")
    op.drop_table("organizations")
