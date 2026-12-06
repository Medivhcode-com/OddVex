"""Migration 0013 (F02): two columns and two tables, on a database that already has rows.

Runs on SQLite always and on the external database (PostgreSQL 16 or 17 in CI) when one is
configured, like ``test_profile_migration.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import DateTime, bindparam, inspect, text

from oddvex_api.auth.security import hash_password
from oddvex_api.db import Base, make_engine

from .conftest import PASSWORD, _reset_external_database
from .test_migrations_seed_openapi import _database_urls, alembic_config

#: This item's revision, and the one it is applied on top of (0012, F01's
#: ``entitlement_uses``, merged before this item).
REVISION = "0013"
PREVIOUS = "0012"
NEW_TABLES = {"sync_source_records", "sync_inbox_resolutions"}


def test_0013_is_additive_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and revision.down_revision == PREVIOUS
    source = Path(revision.path).read_text()
    assert source.count('op.add_column("sync_import_runs"') == 2
    assert source.count("op.create_table(") == 2
    for forbidden in ("op.alter_column", "op.execute", "batch_alter_table"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0013_with_existing_data_then_downgrade(backend: str, tmp_path: Path) -> None:
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0013.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert before == PREVIOUS
    command.upgrade(config, before)
    engine = make_engine(url)
    assert not NEW_TABLES & set(inspect(engine).get_table_names())

    # Rows written by the release before: a user with a bet, a leg, a connection and runs.
    stamp = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    at = bindparam("at", type_=DateTime(timezone=True))
    user, bet, connection = "u" * 32, "b" * 32, "c" * 32
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, email, password_hash, display_name, role, is_active, "
                "age_confirmed_at, created_at, token_version, plan, status, search_key) VALUES "
                "(:id, 'old@example.test', :hash, 'Old', 'user', :active, :at, :at, 0, 'free', "
                "'active', 'old')"
            ).bindparams(at),
            {"id": user, "hash": hash_password(PASSWORD), "active": True, "at": stamp},
        )
        conn.execute(
            text(
                "INSERT INTO sync_connections (id, user_id, provider, status, label, "
                "provider_state, created_at) VALUES (:id, :user, 'mock', 'active', 'Old', "
                "'{}', :at)"
            ).bindparams(at),
            {"id": connection, "user": user, "at": stamp},
        )
        for n, status in enumerate(("succeeded", "failed")):
            conn.execute(
                text(
                    "INSERT INTO sync_import_runs (id, connection_id, status, attempts, "
                    "fetched_count, imported_count, duplicate_count, retryable, started_at) "
                    "VALUES (:id, :conn, :status, 1, 1, 1, 0, :no, :at)"
                ).bindparams(at),
                {"id": f"{n}" * 32, "conn": connection, "status": status, "no": False, "at": stamp},
            )
        conn.execute(
            text(
                "INSERT INTO bets (id, user_id, bet_type, status, sport, sportsbook, "
                "sportsbook_key, stake, odds_decimal, odds_source, placed_at, source, "
                "sync_connection_id, external_provider, external_bet_id, created_at, "
                "updated_at) VALUES (:id, :user, 'straight', 'pending', 'nba', 'Northline', "
                "'northline', 10, 1.909091, 'legs', :at, 'sync', :conn, 'mock', 'mock-0001', "
                ":at, :at)"
            ).bindparams(at),
            {"id": bet, "user": user, "conn": connection, "at": stamp},
        )
        conn.execute(
            text(
                "INSERT INTO bet_legs (id, bet_id, position, selection, market, odds_decimal) "
                "VALUES (:id, :bet, 0, 'Northline ML', 'moneyline', 1.909091)"
            ),
            {"id": "l" * 32, "bet": bet},
        )
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM bets")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM bet_legs")).scalar() == 1
        runs = conn.execute(
            text("SELECT status, covered_from, covered_to FROM sync_import_runs ORDER BY id")
        ).all()
        assert [tuple(r) for r in runs] == [("succeeded", None, None), ("failed", None, None)]
        for table in NEW_TABLES:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
    # The new rows go with their bet and their account (the foreign keys cascade).
    with engine.begin() as conn:
        if backend == "sqlite":
            conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.execute(
            text(
                "INSERT INTO sync_source_records (bet_id, user_id, external_bet_id, sportsbook, "
                "placed_at, first_selection, status, stake, leg_results, seen_at) VALUES "
                "(:bet, :user, 'mock-0001', 'Northline', :at, 'Northline ML', 'pending', 10, "
                "'[null]', :at)"
            ).bindparams(at),
            {"bet": bet, "user": user, "at": stamp},
        )
        conn.execute(
            text(
                "INSERT INTO sync_inbox_resolutions (id, user_id, exception_id, kind, action, "
                "shown, created_at) VALUES (:id, :user, 'gap_x', 'gap', 'dismiss', '{}', :at)"
            ).bindparams(at),
            {"id": "r" * 32, "user": user, "at": stamp},
        )
        conn.execute(text("UPDATE sync_import_runs SET covered_from = '2026-03-01'"))
    with engine.begin() as conn:
        if backend == "sqlite":
            conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.execute(text("DELETE FROM bets WHERE id = :id"), {"id": bet})
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sync_source_records")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM sync_inbox_resolutions")).scalar() == 1
    engine.dispose()

    # Head: models and migrations agree.
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == [], diff
    engine.dispose()
    command.check(config)

    # Down to the revision before: only the two tables and the two columns go.
    command.downgrade(config, before)
    engine = make_engine(url)
    inspector = inspect(engine)
    assert not NEW_TABLES & set(inspector.get_table_names())
    columns = {c["name"] for c in inspector.get_columns("sync_import_runs")}
    assert not {"covered_from", "covered_to"} & columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sync_import_runs")).scalar() == 2
        assert conn.execute(text("SELECT email FROM users")).scalar() == "old@example.test"
    engine.dispose()

    # Up again: empty tables and null columns.
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sync_inbox_resolutions")).scalar() == 0
        assert (
            conn.execute(
                text("SELECT count(*) FROM sync_import_runs WHERE covered_from IS NOT NULL")
            ).scalar()
            == 0
        )
    engine.dispose()
    command.downgrade(config, "base")
    if backend != "sqlite":
        _reset_external_database(url)
