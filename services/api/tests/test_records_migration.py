"""Migration 0016 (F05): two new tables, on a database that already has rows.

Runs on SQLite always and on the external database (PostgreSQL 16 or 17 in CI) when one
is configured, like the other migration tests.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import DateTime, bindparam, inspect, text

from oddvex_api.auth.security import hash_password
from oddvex_api.db import Base, make_engine
from oddvex_api.flags.service import set_flag

from .conftest import PASSWORD, AppFactory, _reset_external_database
from .test_migrations_seed_openapi import _database_urls, alembic_config

REVISION = "0016"
TABLES = {"records_statements", "records_statement_rows"}


def test_0016_is_additive_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and isinstance(revision.down_revision, str)
    source = Path(revision.path).read_text()
    assert source.count("op.create_table(") == 2 and source.count("op.drop_table(") == 2
    for forbidden in ("op.alter_column", "op.add_column", "op.drop_column", "op.execute"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0016_with_existing_data_then_downgrade(
    backend: str, tmp_path: Path, make_app: AppFactory
) -> None:
    """Existing rows are untouched, the new tables start empty and work on the upgraded
    database, the rows go with their account, and the downgrade removes the two tables
    and nothing else."""
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0016.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
    assert not TABLES & set(inspect(engine).get_table_names())

    stamp = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    at = bindparam("at", type_=DateTime(timezone=True))
    with engine.begin() as connection:
        for user_id, email in (("u" * 32, "old@example.test"), ("v" * 32, "other@example.test")):
            connection.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, display_name, role, "
                    "is_active, age_confirmed_at, created_at, token_version, plan, status, "
                    "search_key) VALUES (:id, :email, :hash, 'Old', 'user', :active, "
                    ":at, :at, 0, 'free', 'active', 'old')"
                ).bindparams(at),
                {
                    "id": user_id,
                    "email": email,
                    "hash": hash_password(PASSWORD),
                    "active": True,
                    "at": stamp,
                },
            )
        connection.execute(
            text(
                "INSERT INTO bets (id, user_id, bet_type, status, result, sport, sportsbook, "
                "sportsbook_key, stake, odds_decimal, odds_source, payout, profit, placed_at, "
                "settled_at, source, created_at, updated_at) VALUES (:id, :user, 'straight', "
                "'settled', 'won', 'nba', 'Fixture Book A', 'fixture book a', 10, 2.0, "
                "'legs', 20, 10, :at, :at, 'manual', :at, :at)"
            ).bindparams(at),
            {"id": "b" * 32, "user": "u" * 32, "at": stamp},
        )
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM bets")).scalar() == 1
        assert connection.execute(text("SELECT count(*) FROM users")).scalar() == 2
        for table in TABLES:
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
    # Rows of the other account go with it (both foreign keys cascade).
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO records_statements (id, user_id, kind, label, sportsbook, books, "
                "period_start, period_end, row_count, created_at) VALUES ('s', :user, "
                "'sportsbook_statement', 'Old', 'Fixture Book A', "
                "'[[\"Fixture Book A\", \"fixture book a\"]]', '2026-01-01', '2026-01-31', 1, :at)"
            ).bindparams(at),
            {"user": "v" * 32, "at": stamp},
        )
        connection.execute(
            text(
                "INSERT INTO records_statement_rows (id, statement_id, book, settled_on, profit) "
                "VALUES ('r', 's', 0, '2026-01-05', 1.25)"
            )
        )
    with engine.begin() as connection:
        if backend == "sqlite":
            connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": "v" * 32})
    with engine.connect() as connection:
        for table in TABLES:
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
    engine.dispose()

    # Head: models and migrations agree, and the records pack works for the old account.
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], diff
    command.check(config)
    engine.dispose()
    app = make_app(database_url=url, env="production", jwt_secret="k" * 48)
    with TestClient(app) as client:
        with app.state.session_factory() as db:
            set_flag(db, "records_pack", True)
            db.commit()
        token = client.post(
            "/v1/auth/login", json={"email": "old@example.test", "password": PASSWORD}
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        imported = client.post(
            "/v1/records/statements",
            json={
                "label": "Old book",
                "kind": "sportsbook_statement",
                "sportsbook": "Fixture Book A",
                "period_start": "2026-03-01",
                "period_end": "2026-03-10",
                "date_format": "iso",
                "columns": {"date": "Date", "profit": "Net"},
                "csv": "Date,Net\n2026-03-10,10.00\n",
            },
            headers=headers,
        )
        assert imported.status_code == 201, imported.text
        assert imported.json()["unmatched_sportsbooks"] == []
    app.state.engine.dispose()

    command.downgrade(config, before)
    engine = make_engine(url)
    assert not TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM bets")).scalar() == "b" * 32
        assert connection.execute(text("SELECT email FROM users")).scalar() == "old@example.test"
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == before
        )
    engine.dispose()
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        for table in TABLES:
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
    engine.dispose()
    command.downgrade(config, "base")
    engine = make_engine(url)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()
    if backend != "sqlite":
        _reset_external_database(url)
