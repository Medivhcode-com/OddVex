"""Migration 0017 (F06): one boolean column on a ``profile_settings`` table that has rows.

Runs on SQLite always and on the external database (PostgreSQL 16 or 17 in CI) when one
is configured. The file name matches ``tests/test_profile_*.py``, so the PostgreSQL 17 job
runs it too.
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
from .test_dollar_view_done_when import enable_dollar_view
from .test_migrations_seed_openapi import _database_urls, alembic_config

REVISION = "0017"


def test_0017_adds_one_column_and_nothing_else() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and isinstance(revision.down_revision, str)
    source = Path(revision.path).read_text()
    assert source.count("op.add_column(") == 1 and source.count("drop_column(") == 1
    for forbidden in ("op.create_table", "op.drop_table", "op.alter_column", "op.execute"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0017_with_existing_rows_then_downgrade(
    backend: str, tmp_path: Path, make_app: AppFactory
) -> None:
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0017.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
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
        # One row with the defaults, one with a state, books, a unit size and a quiet.
        connection.execute(
            text(
                "INSERT INTO profile_settings (user_id, books_held, created_at, updated_at) "
                "VALUES (:user, '[]', :at, :at)"
            ).bindparams(at),
            {"user": "u" * 32, "at": stamp},
        )
        connection.execute(
            text(
                "INSERT INTO profile_settings (user_id, state, books_held, odds_format, "
                "unit_size, quiet_user_on, quiet_user_since, version, created_at, updated_at) "
                "VALUES (:user, 'NJ', '[\"summit\"]', 'decimal', 25.50, :on, :at, 3, :at, :at)"
            ).bindparams(at),
            {"user": "v" * 32, "on": True, "at": stamp},
        )
    columns = "state, books_held, odds_format, unit_size, quiet_user_on, version"
    with engine.connect() as connection:
        rows_before = [
            tuple(r)
            for r in connection.execute(
                text(f"SELECT {columns} FROM profile_settings ORDER BY user_id")
            )
        ]
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as connection:
        rows_after = connection.execute(
            text(f"SELECT {columns}, dollar_view FROM profile_settings ORDER BY user_id")
        ).all()
    assert [tuple(r)[:-1] for r in rows_after] == rows_before
    assert [bool(r[-1]) for r in rows_after] == [False, False]
    engine.dispose()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], diff
    engine.dispose()
    app = make_app(database_url=url, env="production", jwt_secret="k" * 48)
    with TestClient(app) as client:
        enable_profile(app)
        enable_dollar_view(app)
        token = client.post(
            "/v1/auth/login", json={"email": "other@example.test", "password": PASSWORD}
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        document = client.get("/v1/me/profile", headers=headers).json()
        assert (document["state"], document["dollar_view"], document["version"]) == (
            "NJ",
            False,
            3,
        )
        changed = client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers)
        assert changed.status_code == 200 and changed.json()["version"] == 4
    app.state.engine.dispose()

    # The downgrade drops the column and keeps every row and every other value.
    command.downgrade(config, before)
    engine = make_engine(url)
    names = {c["name"] for c in inspect(engine).get_columns("profile_settings")}
    assert "dollar_view" not in names
    with engine.connect() as connection:
        rows = [
            tuple(r)
            for r in connection.execute(
                text(f"SELECT {columns} FROM profile_settings ORDER BY user_id")
            )
        ]
    assert rows[0] == rows_before[0]
    assert rows[1][:5] == rows_before[1][:5] and rows[1][5] == 4
    engine.dispose()
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    if backend != "sqlite":
        _reset_external_database(url)
