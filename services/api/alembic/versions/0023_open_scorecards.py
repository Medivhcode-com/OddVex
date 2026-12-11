"""Open scorecards (F12).

Revision ID: 0023
Revises: 0017
Create Date: 2026-12-03

Additive only: three new tables, ``scorecard_series``, ``scorecard_games`` and
``scorecard_records``, and the triggers that make them append-only (on PostgreSQL also
their function, ``scorecard_append_only``). No existing table is touched and no data is
moved; the tables start empty and are written only by ``scripts/build_scorecards.py``
while the ``open_scorecards`` flag is on.

Append-only by the database: on SQLite a ``BEFORE UPDATE`` and a ``BEFORE DELETE``
trigger per table abort the statement, and a ``BEFORE INSERT`` trigger aborts an insert
that meets an existing row on one of the table's unique keys (an ``INSERT OR REPLACE``
would otherwise delete that row without firing the ``DELETE`` trigger); on PostgreSQL a
row trigger refuses every ``UPDATE`` and ``DELETE`` (an upsert included) and a statement
trigger every ``TRUNCATE``. ``DROP TABLE`` is
not stopped, so the downgrade (and a test database wipe) still works.

The downgrade drops the triggers, the three tables and the function. It deletes every
scorecard record, which nothing can rebuild once the archive has pruned the quotes, so it
is destructive: never run it on the preview without a dump (``ops.sh`` takes one before
every deploy; ``ACTION=rollback`` never runs a downgrade).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0017"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("scorecard_series", "scorecard_games", "scorecard_records")
_FUNCTION = (
    "CREATE OR REPLACE FUNCTION scorecard_append_only() RETURNS trigger LANGUAGE plpgsql "
    "AS $$ BEGIN RAISE EXCEPTION 'scorecard rows are append-only'; END $$;"
)


#: Each table's unique keys, primary key first (``db.models.SCORECARD_UNIQUE_KEYS``).
_UNIQUE_KEYS: dict[str, tuple[tuple[str, ...], ...]] = {
    "scorecard_series": (
        ("id",),
        ("signal", "provider", "signal_version", "scoring_version", "rules_version"),
    ),
    "scorecard_games": (("id",), ("series_id", "event_id")),
    "scorecard_records": (("id",),),
}


def _meets_a_row(table: str) -> str:
    return " OR ".join(
        "(" + " AND ".join(f"{column} = NEW.{column}" for column in key) + ")"
        for key in _UNIQUE_KEYS[table]
    )


def _triggers(table: str, dialect: str) -> list[str]:
    if dialect == "postgresql":
        return [
            f"CREATE TRIGGER trg_{table}_no_change BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION scorecard_append_only();",
            f"CREATE TRIGGER trg_{table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION scorecard_append_only();",
        ]
    if dialect == "sqlite":
        return [
            f"CREATE TRIGGER trg_{table}_no_{verb.lower()} BEFORE {verb} ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'scorecard rows are append-only'); END;"
            for verb in ("UPDATE", "DELETE")
        ] + [
            f"CREATE TRIGGER trg_{table}_no_replace BEFORE INSERT ON {table} "
            f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {_meets_a_row(table)}) "
            "BEGIN SELECT RAISE(ABORT, 'scorecard rows are append-only'); END;"
        ]
    return []


def _trigger_names(table: str, dialect: str) -> list[str]:
    if dialect == "postgresql":
        return [f"trg_{table}_no_change", f"trg_{table}_no_truncate"]
    if dialect == "sqlite":
        return [f"trg_{table}_no_update", f"trg_{table}_no_delete", f"trg_{table}_no_replace"]
    return []


def upgrade() -> None:
    op.create_table(
        "scorecard_series",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("signal", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("signal_method", sa.String(length=64), nullable=False),
        sa.Column("signal_version", sa.Integer(), nullable=False),
        sa.Column("scoring_method", sa.String(length=64), nullable=False),
        sa.Column("scoring_version", sa.Integer(), nullable=False),
        sa.Column("rules_version", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scorecard_series")),
        sa.UniqueConstraint(
            "signal",
            "provider",
            "signal_version",
            "scoring_version",
            "rules_version",
            name="uq_scorecard_series_key",
        ),
    )
    op.create_table(
        "scorecard_games",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("league", sa.String(length=32), nullable=False),
        sa.Column("home_team_id", sa.String(length=64), nullable=False),
        sa.Column("away_team_id", sa.String(length=64), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=64), nullable=True),
        sa.Column("first_captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closing_captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("captures_read", sa.Integer(), nullable=False),
        sa.Column("captures_skipped", sa.Integer(), nullable=False),
        sa.Column("capture_gaps", sa.Integer(), nullable=False),
        sa.Column("outcome_checks", sa.Integer(), nullable=False),
        sa.Column("outcome_abstentions", sa.Integer(), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False),
        sa.Column("over_cap", sa.Integer(), nullable=False),
        sa.Column("flag_errors", sa.Integer(), nullable=False),
        sa.Column("final_home", sa.Integer(), nullable=True),
        sa.Column("final_away", sa.Integer(), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["scorecard_series.id"],
            name=op.f("fk_scorecard_games_series_id_scorecard_series"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scorecard_games")),
        sa.UniqueConstraint("series_id", "event_id", name="uq_scorecard_games_key"),
    )
    op.create_table(
        "scorecard_records",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("league", sa.String(length=32), nullable=False),
        sa.Column("market", sa.String(length=16), nullable=False),
        sa.Column("outcome_key", sa.String(length=16), nullable=False),
        sa.Column("outcome_name", sa.String(length=80), nullable=False),
        sa.Column("sportsbook_id", sa.String(length=64), nullable=False),
        sa.Column("flagged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consensus_probability", sa.Float(), nullable=False),
        sa.Column("edge", sa.Float(), nullable=False),
        sa.Column("clv", sa.Float(), nullable=True),
        sa.Column("closing_reason", sa.String(length=32), nullable=True),
        sa.Column("result", sa.String(length=8), nullable=True),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["game_id"],
            ["scorecard_games.id"],
            name=op.f("fk_scorecard_records_game_id_scorecard_games"),
        ),
        sa.ForeignKeyConstraint(
            ["series_id"],
            ["scorecard_series.id"],
            name=op.f("fk_scorecard_records_series_id_scorecard_series"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scorecard_records")),
    )
    op.create_index(
        "ix_scorecard_records_series",
        "scorecard_records",
        ["series_id", "game_id", "id"],
        unique=False,
    )
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(_FUNCTION)
    for table in _TABLES:
        for statement in _triggers(table, dialect):
            op.execute(statement)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    for table in reversed(_TABLES):
        for name in _trigger_names(table, dialect):
            if dialect == "postgresql":
                op.execute(f"DROP TRIGGER IF EXISTS {name} ON {table};")
            else:
                op.execute(f"DROP TRIGGER IF EXISTS {name};")
    op.drop_index("ix_scorecard_records_series", table_name="scorecard_records")
    op.drop_table("scorecard_records")
    op.drop_table("scorecard_games")
    op.drop_table("scorecard_series")
    if dialect == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS scorecard_append_only();")
