"""Migration 0011 (P0.4): one new table, on a database that already has rows.

Runs on SQLite always and on the external database (PostgreSQL 16 or 17 in CI) when one
is configured, like the migration tests in ``test_migrations_seed_openapi.py``.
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

from .conftest import PASSWORD, AppFactory, _reset_external_database
from .profile_support import enable_profile
from .test_migrations_seed_openapi import _database_urls, alembic_config

#: The revision this migration is applied on top of (the coordinator re-points it when
#: the items before this one are merged; the test follows).
REVISION = "0011"


def test_0011_is_additive_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and isinstance(revision.down_revision, str)
    source = Path(revision.path).read_text()
    assert source.count("op.create_table(") == 1 and "op.drop_table(" in source
    for forbidden in ("op.alter_column", "op.add_column", "op.drop_column", "op.execute"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0011_with_existing_data_then_downgrade(
    backend: str, tmp_path: Path, make_app: AppFactory
) -> None:
    """Existing rows are untouched, the new table starts empty with its defaults, the
    profile works on the upgraded database, the row goes with its account, and the
    downgrade removes the table and nothing else."""
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0011.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
    assert "profile_settings" not in inspect(engine).get_table_names()

    # Rows written by the release before: two accounts, one of them with a bet.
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
                "INSERT INTO bets (id, user_id, bet_type, status, sport, sportsbook, "
                "sportsbook_key, stake, odds_decimal, odds_source, placed_at, source, "
                "created_at, updated_at) VALUES (:id, :user, 'straight', 'pending', 'nba', "
                "'Northline', 'northline', 10, 1.909091, 'legs', :at, 'manual', :at, :at)"
            ).bindparams(at),
            {"id": "b" * 32, "user": "u" * 32, "at": stamp},
        )
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM bets")).scalar() == 1
        assert connection.execute(text("SELECT count(*) FROM users")).scalar() == 2
        assert connection.execute(text("SELECT count(*) FROM profile_settings")).scalar() == 0
    # A row that gives only what has no server default reads back the defaults: the
    # unknown state is a stored value.
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO profile_settings (user_id, books_held, created_at, updated_at) "
                "VALUES (:user, '[]', :at, :at)"
            ).bindparams(at),
            {"user": "v" * 32, "at": stamp},
        )
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT state, odds_format, unit_size, display_mode, quiet_user_on, "
                "quiet_plan_on, plan_mode, version FROM profile_settings"
            )
        ).one()
        # No odds format until the user chooses one.
        assert tuple(row)[:4] == ("unknown", None, None, "standard")
        assert (bool(row[4]), bool(row[5]), row[6], row[7]) == (False, False, "off", 0)
    # The row goes with its account (the foreign key cascades).
    with engine.begin() as connection:
        if backend == "sqlite":
            connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": "v" * 32})
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM profile_settings")).scalar() == 0
    engine.dispose()

    # Head: models and migrations agree, and the profile works for the old account.
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], diff
    command.check(config)
    engine.dispose()
    app = make_app(database_url=url, env="production", jwt_secret="k" * 48)
    with TestClient(app) as client:
        enable_profile(app)
        token = client.post(
            "/v1/auth/login", json={"email": "old@example.test", "password": PASSWORD}
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/v1/me/profile", headers=headers).json()["state"] == "unknown"
        changed = client.patch(
            "/v1/me/profile",
            json={"state": "NJ", "books_held": ["summit"], "unit_size": 20},
            headers=headers,
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["version"] == 1 and changed.json()["books_held"] == ["summit"]
    app.state.engine.dispose()

    # Downgrade to the revision before removes only the new table.
    command.downgrade(config, before)
    engine = make_engine(url)
    assert "profile_settings" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM bets")).scalar() == "b" * 32
        assert connection.execute(text("SELECT email FROM users")).scalar() == "old@example.test"
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == before
        )
    engine.dispose()

    # Up again: an empty table.
    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM profile_settings")).scalar() == 0
    engine.dispose()
    command.downgrade(config, "base")
    engine = make_engine(url)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()
    if backend != "sqlite":
        _reset_external_database(url)
