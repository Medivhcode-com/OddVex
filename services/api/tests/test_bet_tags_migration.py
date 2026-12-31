"""Migration 0026 (F15): three new tables, on a database that already has rows.

Runs on SQLite always and on the external database (PostgreSQL 16 or 17 in CI) when one is
configured, like ``test_sync_inbox_migration.py``.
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

REVISION = "0026"
NEW_TABLES = {"bet_tags", "bet_tag_links", "bet_tag_rules"}


def test_0026_is_additive_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and isinstance(revision.down_revision, str)
    source = Path(revision.path).read_text()
    assert source.count("op.create_table(") == 3
    for forbidden in ("op.add_column", "op.alter_column", "op.execute", "batch_alter_table"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0026_with_existing_data_then_downgrade(backend: str, tmp_path: Path) -> None:
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0026.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
    assert not NEW_TABLES & set(inspect(engine).get_table_names())

    stamp = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    at = bindparam("at", type_=DateTime(timezone=True))
    users, bets = ("u" * 32, "v" * 32), ("b" * 32, "c" * 32)
    with engine.begin() as conn:
        for n, user in enumerate(users):
            conn.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, display_name, role, "
                    "is_active, age_confirmed_at, created_at, token_version, plan, status, "
                    "search_key) VALUES (:id, :email, :hash, 'Old', 'user', :active, :at, :at, "
                    "0, 'free', 'active', :key)"
                ).bindparams(at),
                {
                    "id": user,
                    "email": f"old{n}@example.test",
                    "key": f"old{n}",
                    "hash": hash_password(PASSWORD),
                    "active": True,
                    "at": stamp,
                },
            )
        for bet, user in zip(bets, users, strict=True):
            conn.execute(
                text(
                    "INSERT INTO bets (id, user_id, bet_type, status, sport, sportsbook, "
                    "sportsbook_key, stake, odds_decimal, odds_source, placed_at, source, "
                    "created_at, updated_at) VALUES (:id, :user, 'straight', 'pending', 'nba', "
                    "'Northline', 'northline', 10, 1.909091, 'legs', :at, 'manual', :at, :at)"
                ).bindparams(at),
                {"id": bet, "user": user, "at": stamp},
            )
            conn.execute(
                text(
                    "INSERT INTO bet_legs (id, bet_id, position, selection, market, "
                    "odds_decimal) VALUES (:id, :bet, 0, 'Northline ML', 'moneyline', 1.909091)"
                ),
                {"id": bet[:-1] + "l", "bet": bet},
            )
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM bets")).scalar() == 2
        assert conn.execute(text("SELECT count(*) FROM bet_legs")).scalar() == 2
        for table in NEW_TABLES:
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
    with engine.begin() as conn:
        if backend == "sqlite":
            conn.execute(text("PRAGMA foreign_keys=ON"))
        for n, (user, bet) in enumerate(zip(users, bets, strict=True)):
            tag = f"{n}" * 32
            conn.execute(
                text(
                    "INSERT INTO bet_tags (id, user_id, name, name_key, created_at) VALUES "
                    "(:id, :user, 'Own model', 'own model', :at)"
                ).bindparams(at),
                {"id": tag, "user": user, "at": stamp},
            )
            conn.execute(
                text(
                    "INSERT INTO bet_tag_links (bet_id, tag_id, user_id, via, created_at) "
                    "VALUES (:bet, :tag, :user, 'hand', :at)"
                ).bindparams(at),
                {"bet": bet, "tag": tag, "user": user, "at": stamp},
            )
            conn.execute(
                text(
                    "INSERT INTO bet_tag_rules (id, user_id, tag_id, conditions, created_at) "
                    "VALUES (:id, :user, :tag, :conditions, :at)"
                ).bindparams(at),
                {
                    "id": f"r{n}" * 16,
                    "user": user,
                    "tag": tag,
                    "conditions": '{"sport": "nba"}',
                    "at": stamp,
                },
            )
    # The same folded name twice in one account is refused by the unique index.
    with pytest.raises(Exception), engine.begin() as conn:  # noqa: B017 - either driver
        conn.execute(
            text(
                "INSERT INTO bet_tags (id, user_id, name, name_key, created_at) VALUES "
                "(:id, :user, 'OWN MODEL', 'own model', :at)"
            ).bindparams(at),
            {"id": "d" * 32, "user": users[0], "at": stamp},
        )
    # Deleting a bet removes its links; deleting an account removes its tags and rules.
    with engine.begin() as conn:
        if backend == "sqlite":
            conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.execute(text("DELETE FROM bets WHERE id = :id"), {"id": bets[0]})
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": users[1]})
    with engine.connect() as conn:
        counts = [
            conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            for table in ("bet_tags", "bet_tag_links", "bet_tag_rules", "bets", "bet_legs")
        ]
        assert counts == [1, 0, 1, 0, 0]
    engine.dispose()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == [], diff
    engine.dispose()
    command.check(config)

    command.downgrade(config, before)
    engine = make_engine(url)
    assert not NEW_TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT email FROM users")).scalar() == "old0@example.test"
    engine.dispose()
    command.downgrade(config, "base")
    if backend != "sqlite":
        _reset_external_database(url)
