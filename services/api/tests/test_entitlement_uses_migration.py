"""Migration 0012 (F01): one new table, ``entitlement_uses``, on a database that already
has rows. SQLite always, and the external database when one is configured."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import DateTime, bindparam, inspect, text
from sqlalchemy.exc import IntegrityError

from oddvex_api.auth.security import hash_password
from oddvex_api.db import Base, make_engine

from .conftest import PASSWORD, _reset_external_database
from .test_migrations_seed_openapi import _database_urls, alembic_config

#: This migration, and the revision it is applied on top of (the coordinator re-points
#: ``down_revision`` when items before this one are merged; the test follows).
REVISION = "0012"


def test_0012_is_additive_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and revision.down_revision == "0011"
    source = Path(revision.path).read_text()
    assert source.count("op.create_table(") == 1 and "op.drop_table(" in source
    for forbidden in ("op.alter_column", "op.add_column", "op.drop_column", "op.execute"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0012_with_existing_data_then_downgrade(backend: str, tmp_path: Path) -> None:
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0012.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
    assert "entitlement_uses" not in inspect(engine).get_table_names()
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
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM users")).scalar() == 2
        assert connection.execute(text("SELECT count(*) FROM entitlement_uses")).scalar() == 0
    insert = text(
        "INSERT INTO entitlement_uses (user_id, feature, window_start, used) "
        "VALUES (:user, :feature, :at, :used)"
    ).bindparams(at)
    with engine.begin() as connection:
        connection.execute(insert, {"user": "v" * 32, "feature": "f", "at": stamp, "used": 1})
    # One row per account and feature; a count is never negative.
    for values in (
        {"user": "v" * 32, "feature": "f", "at": stamp, "used": 2},
        {"user": "u" * 32, "feature": "f", "at": stamp, "used": -1},
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(insert, values)
    # The row goes with its account.
    with engine.begin() as connection:
        if backend == "sqlite":
            connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": "v" * 32})
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM entitlement_uses")).scalar() == 0
    engine.dispose()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], diff
    command.check(config)
    engine.dispose()

    command.downgrade(config, before)
    engine = make_engine(url)
    assert "entitlement_uses" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT email FROM users")).scalar() == "old@example.test"
        assert (
            connection.execute(text("SELECT version_num FROM alembic_version")).scalar() == before
        )
    engine.dispose()
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = make_engine(url)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()
    if backend != "sqlite":
        _reset_external_database(url)
