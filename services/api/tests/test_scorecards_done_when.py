"""The "Done when" lines of F12 Open Scorecards (MED-89), one test each:

1. The value-flag scorecard builds from the snapshot archive.
2. Records are append-only.
3. A new method version starts a new series.

No wall clock and no sleep: the test moves the provider clock. Every expected number is
worked out by hand from the quotes ``scorecard_support`` sets (its docstrings show the
arithmetic).
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import UniqueConstraint, inspect, select, text
from sqlalchemy.exc import DatabaseError, IntegrityError, OperationalError

from oddvex_api.db import ScorecardGame, ScorecardRecord, ScorecardSeries
from oddvex_api.db.models import SCORECARD_MODELS, SCORECARD_UNIQUE_KEYS
from oddvex_api.provenance import registry
from oddvex_api.scorecards import builder
from oddvex_api.scorecards.signals import SIGNALS, VALUE_FLAGS

from .conftest import EXTERNAL_DATABASE_URL, AppFactory, SettingsFactory, _reset_external_database
from .scorecard_support import (
    FLAGGED_MONEYLINE,
    STEP,
    T0,
    ScoreEnv,
    make_score_env,
    rows_of,
    score_env,
    simple_game,
    snapshot_tables,
    total,
    two_game_scenario,
)
from .test_migrations_seed_openapi import alembic_config

__all__ = ["score_env"]


def _client(make_app: AppFactory, env: ScoreEnv) -> TestClient:
    return TestClient(make_app(provider=env.desk))


def _record_view(row: ScorecardRecord) -> dict[str, Any]:
    out = row.record["outputs"]
    return {
        "event_id": row.event_id,
        "market": row.market,
        "outcome": row.outcome_key,
        "book": row.sportsbook_id,
        "flagged_at": row.flagged_at,
        "price": out["best_price"]["american"],
        "line": out["line"],
        "consensus": row.consensus_probability,
        "books": out["books_in_consensus"],
        "edge": row.edge,
        "closing_probability": out["closing_probability"],
        "closing_books": out["closing_books"],
        "clv": row.clv,
        "beat": out["beat_close"],
        "reason": row.closing_reason,
        "result": row.result,
    }


# ---------------------------------------------------------------- Done when 1
def test_value_flag_scorecard_builds_from_the_snapshot_archive(
    score_env: ScoreEnv, make_settings: SettingsFactory, make_app: AppFactory
) -> None:
    env = score_env
    a, b, start = two_game_scenario(env)
    c1, c2, c3 = start - 3 * STEP, start - 2 * STEP, start - STEP

    # After capture and before building: the live provider now quotes something else and
    # refuses every odds read, and the stale threshold is changed. The build must use the
    # archived quotes and the thresholds of the runs that captured them.
    for game in (a, b):
        for market in ("moneyline", "spread", "total"):
            env.desk.quote(game, market, [("oldmill", "open", 1, total(1.5, 900, 900))])
    env.desk.odds_broken = True
    changed = make_settings(stale_pregame_seconds=10)
    results = [env.build(settings=changed) for _ in range(3)]
    assert [r.scored for r in results] == [1, 1, 0]
    assert sum(r.records for r in results) == 4

    with env.session_factory() as db:
        series = rows_of(db, ScorecardSeries)
        assert len(series) == 1
        games = {g.event_id: g for g in rows_of(db, ScorecardGame)}
        records = [_record_view(r) for r in rows_of(db, ScorecardRecord)]
    assert set(games) == {a, b}
    assert games[a].status == games[b].status == "scored"
    assert games[a].closing_captured_at == c3  # L (in progress) was 8 minutes later
    assert (games[a].final_home, games[a].final_away) == (100, 98)
    assert games[a].captures_read == 3 and games[a].captures_skipped == 0
    expected = [
        # first capture only (gone by the close): summit home +105 against 0.5, 0.5
        {
            "event_id": a,
            "market": "moneyline",
            "outcome": "home",
            "book": "summit",
            "flagged_at": c1,
            "price": 105,
            "line": None,
            "consensus": 0.5,
            "books": 2,
            "edge": 0.025,
            # mean no-vig home at the close: (0.521739 + 0.510831 + 0.517350) / 3
            "closing_probability": 0.516646,
            "closing_books": 3,
            "clv": 0.059124,  # 2.05 * 0.516646 - 1
            "beat": True,
            "reason": None,
            "result": "won",
        },
        # away +3.5 at blueharbor; the -3.5 group is gone at the close
        {
            "event_id": a,
            "market": "spread",
            "outcome": "away",
            "book": "blueharbor",
            "flagged_at": c2,
            "price": 105,
            "line": 3.5,
            "consensus": 0.5,
            "books": 2,
            "edge": 0.025,
            "closing_probability": None,
            "closing_books": None,
            "clv": None,
            "beat": None,
            "reason": "line_not_quoted_at_close",
            "result": "won",  # 98 + 3.5 > 100 (with the group key -3.5 it would lose)
        },
        # the same flag on a second line: a second record, closed at its own capture
        {
            "event_id": a,
            "market": "spread",
            "outcome": "away",
            "book": "blueharbor",
            "flagged_at": c3,
            "price": 105,
            "line": 4.5,
            "consensus": 0.5,
            "books": 2,
            "edge": 0.025,
            # (0.5 + 0.5 + 0.487805 / 1.043361) / 3
            "closing_probability": 0.489177,
            "closing_books": 3,
            "clv": 0.002813,  # 2.05 * 0.489177 - 1
            "beat": True,
            "reason": None,
            "result": "won",
        },
        # game B: kestrel over 210.5 at +110
        {
            "event_id": b,
            "market": "total",
            "outcome": "over",
            "book": "kestrel",
            "flagged_at": c3,
            "price": 110,
            "line": 210.5,
            "consensus": 0.5,
            "books": 2,
            "edge": 0.05,
            # (0.5 + 0.5 + 0.476190 / 1.041408) / 3
            "closing_probability": 0.485752,
            "closing_books": 3,
            "clv": 0.020079,  # 2.1 * 0.485752 - 1
            "beat": True,
            "reason": None,
            "result": "won",  # 118 + 110 = 228 > 210.5
        },
    ]
    assert sorted(records, key=lambda r: (r["event_id"], r["flagged_at"], r["market"])) == expected

    # The routes serve the same records and counts.
    with _client(make_app, env) as client:
        index = client.get("/v1/scorecards")
        assert index.status_code == 200, index.text
        brief = index.json()["signals"][0]["series"][0]
        assert (brief["records"], brief["games_with_records"], brief["games_considered"]) == (
            4,
            2,
            2,
        )
        page = client.get(f"/v1/scorecards/value_flags/series/{brief['id']}/records")
        assert page.status_code == 200, page.text
        served = page.json()["records"]
        assert [r["id"] for r in served] == sorted((r["id"] for r in served), reverse=True)
        by_id = {(r["event"]["id"], r["market"], r["line"]): r for r in served}
        for want in expected:
            got = by_id[(want["event_id"], want["market"], want["line"])]
            assert got["sportsbook"]["key"] == want["book"]
            assert got["price"]["american"] == want["price"]
            assert got["consensus_probability"] == want["consensus"]
            assert got["books_in_consensus"] == want["books"]
            assert got["edge"] == want["edge"]
            assert got["closing_probability"] == want["closing_probability"]
            assert got["closing_books"] == want["closing_books"]
            assert got["clv"] == want["clv"]
            assert got["beat_close"] == want["beat"]
            assert got["closing_reason"] == want["reason"]
            assert got["result"] == want["result"]
        detail = client.get(f"/v1/scorecards/value_flags/series/{brief['id']}")
        assert detail.status_code == 200, detail.text
        summary = detail.json()["summary"]
        assert (summary["records"], summary["games"]) == (4, 2)
        assert summary["results"] == {"won": 4, "lost": 0, "push": 0, "no_result": 0}
        assert summary["records_without_close"]["line_not_quoted_at_close"] == 1


def test_value_flag_scorecard_counts_a_game_the_prune_reduced(score_env: ScoreEnv) -> None:
    """A game captured, then moved out of scope for more than the retention, is reduced
    by P0.1's real prune; when it comes back and is played, it is written
    ``archive_pruned`` with no records, never scored from what the prune kept."""
    env = score_env
    desk = env.desk
    env.build(T0)
    start = T0 + timedelta(hours=2)
    game = desk.add_game(start)
    desk.quote(game, "moneyline", FLAGGED_MONEYLINE)
    for k in (3, 2, 1):
        env.capture(start - k * STEP)
    later = T0 + timedelta(days=9)
    desk.set_status(game, "upcoming", start_time=later)  # postponed: out of scope
    report = env.capture(start - STEP + timedelta(days=7, hours=1))
    assert report.prune is not None and report.prune.status == "ok"
    for k in (3, 2, 1):
        env.capture(later - k * STEP)
    desk.go_live(game)
    env.capture(later + timedelta(seconds=120))
    desk.finish(game, 100, 98)
    env.capture(later + timedelta(seconds=480))
    results = env.build_all()
    assert sum(r.archive_pruned for r in results) == 1
    with env.session_factory() as db:
        [row] = rows_of(db, ScorecardGame)
        assert row.event_id == game and row.status == "archive_pruned"
        assert row.record_count == 0 and rows_of(db, ScorecardRecord) == []


# ---------------------------------------------------------------- Done when 2
def _assert_refused(env_engine: Any, statements: list[str]) -> None:
    for statement in statements:
        with (
            pytest.raises((DatabaseError, IntegrityError, OperationalError)),
            env_engine.begin() as connection,
        ):
            connection.execute(text(statement))


def _append_only_checks(engine: Any, session_factory: Any, postgres: bool) -> None:
    for table in ("scorecard_series", "scorecard_games", "scorecard_records"):
        statements = [f"UPDATE {table} SET id = id", f"DELETE FROM {table}"]
        if postgres:
            statements.append(f"TRUNCATE {table} CASCADE")
            # an upsert is an update of the row it meets
            statements.append(
                f"INSERT INTO {table} SELECT * FROM {table} ORDER BY id LIMIT 1 "
                "ON CONFLICT (id) DO UPDATE SET id = EXCLUDED.id"
            )
        else:
            # SQLite's REPLACE deletes the row it meets without firing the DELETE trigger
            columns = [c["name"] for c in inspect(engine).get_columns(table)]
            fresh_id = ", ".join("id + 1000000" if c == "id" else c for c in columns)
            statements += [
                f"INSERT OR REPLACE INTO {table} SELECT * FROM {table} ORDER BY id LIMIT 1",
                f"REPLACE INTO {table} SELECT * FROM {table} ORDER BY id LIMIT 1",
            ]
            if len(SCORECARD_UNIQUE_KEYS[table]) > 1:  # a new id meeting another unique key
                statements.append(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) "
                    f"SELECT {fresh_id} FROM {table} ORDER BY id LIMIT 1"
                )
        _assert_refused(engine, statements)
    with session_factory() as db:
        record = db.scalars(select(ScorecardRecord)).first()
        assert record is not None
        record.edge = 0.5
        with pytest.raises((DatabaseError, IntegrityError, OperationalError)):
            db.flush()
        db.rollback()
        game = db.scalars(select(ScorecardGame)).first()
        assert game is not None
        db.delete(game)
        with pytest.raises((DatabaseError, IntegrityError, OperationalError)):
            db.flush()
        db.rollback()


def test_the_replace_guard_covers_every_unique_key_of_the_scorecard_tables() -> None:
    """The SQLite insert guard must know every unique key: a key it misses could be
    replaced (its row deleted) by an ``INSERT OR REPLACE`` that meets it."""
    for model in SCORECARD_MODELS:
        table = model.__table__
        keys = {tuple(c.name for c in table.primary_key.columns)} | {
            tuple(c.name for c in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        keys |= {tuple(c.name for c in index.columns) for index in table.indexes if index.unique}
        assert set(SCORECARD_UNIQUE_KEYS[table.name]) == keys, table.name
        assert SCORECARD_UNIQUE_KEYS[table.name][0] == ("id",)


@pytest.mark.parametrize("schema", ["create_all", "alembic_head"])
def test_scorecard_records_are_append_only(
    schema: str, make_settings: SettingsFactory, tmp_path: Path
) -> None:
    if schema == "alembic_head":
        url = EXTERNAL_DATABASE_URL or f"sqlite:///{tmp_path / 'head.db'}"
        if EXTERNAL_DATABASE_URL:
            _reset_external_database(url)
        command.upgrade(alembic_config(url), "head")
        settings = make_settings(database_url=url)
    else:
        settings = make_settings()
    env = make_score_env(settings)
    try:
        a, _b, start = two_game_scenario(env)
        env.build_all()
        with env.session_factory() as db:
            before = snapshot_tables(db)
        assert len(before["scorecard_records"]) == 4

        # (a) the database refuses every change, whatever the client
        postgres = env.engine.dialect.name == "postgresql"
        _append_only_checks(env.engine, env.session_factory, postgres)

        # (b) further passes after more captures, a changed live provider and a later
        # final only add rows for new games
        env.desk.finish(a, 90, 99)  # a "later" final: the scored game is never re-read
        env.desk.quote(a, "moneyline", [("summit", "open", 1, total(1.5, 999, 999))])
        new = simple_game(env, start + timedelta(hours=6))
        env.build_all()
        newer = simple_game(env, start + timedelta(hours=12), final=(80, 99))
        env.build_all()
        with env.session_factory() as db:
            after = snapshot_tables(db)
        for table, rows in before.items():
            assert after[table][: len(rows)] == rows
        assert [g["event_id"] for g in after["scorecard_games"]][2:] == [new, newer]
        assert len(after["scorecard_records"]) == 6
    finally:
        env.engine.dispose()
        if schema == "alembic_head" and EXTERNAL_DATABASE_URL:
            _reset_external_database(EXTERNAL_DATABASE_URL)


# ---------------------------------------------------------------- Done when 3
def _register_scoring_v2(monkeypatch: pytest.MonkeyPatch) -> None:
    current = registry.get("scorecard.value_flag", 1)
    v2 = dataclasses.replace(current, version=2)
    monkeypatch.setitem(registry.REGISTRY, ("scorecard.value_flag", 2), v2)
    monkeypatch.setitem(registry.CURRENT, "scorecard.value_flag", 2)
    monkeypatch.setitem(VALUE_FLAGS.signal_version_of, 2, 1)


def test_a_new_method_version_starts_a_new_series(
    score_env: ScoreEnv, make_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = score_env
    env.build(T0)
    first = simple_game(env, T0 + timedelta(hours=2))
    env.build_all()
    # A game first captured under v1, not yet final when v2 arrives.
    early = env.desk.add_game(T0 + timedelta(hours=8))
    env.desk.quote(early, "moneyline", FLAGGED_MONEYLINE)
    env.capture(T0 + timedelta(hours=7) - STEP)
    env.capture(T0 + timedelta(hours=7))  # two captures 360 s apart: no back-off
    with env.session_factory() as db:
        series_1 = snapshot_tables(db)

    _register_scoring_v2(monkeypatch)
    env.build(T0 + timedelta(hours=7, minutes=3))  # series 2 begins here
    env.capture(T0 + timedelta(hours=8) - 2 * STEP)
    env.capture(T0 + timedelta(hours=8) - STEP)
    env.desk.go_live(early)
    env.capture(T0 + timedelta(hours=8, minutes=2))
    env.desk.finish(early, 100, 90)
    env.capture(T0 + timedelta(hours=8, minutes=8))
    second = simple_game(env, T0 + timedelta(hours=10))
    env.build_all()

    # A rules-version bump: a third series.
    monkeypatch.setitem(SIGNALS, "value_flags", dataclasses.replace(VALUE_FLAGS, rules_version=2))
    env.build(T0 + timedelta(hours=11))
    third = simple_game(env, T0 + timedelta(hours=13))
    env.build_all()

    with env.session_factory() as db:
        series = rows_of(db, ScorecardSeries)
        assert [(s.scoring_version, s.rules_version) for s in series] == [(1, 1), (2, 1), (2, 2)]
        tables = snapshot_tables(db)
        games = rows_of(db, ScorecardGame)
        records = rows_of(db, ScorecardRecord)
        by_series = {s.id: s for s in series}
        for record in records:
            owner = by_series[record.series_id]
            assert record.record["method"] == owner.scoring_method
            assert record.record["version"] == owner.scoring_version
        events = {s.id: [g.event_id for g in games if g.series_id == s.id] for s in series}
    # Series 1 is unchanged: no new game, no new record.
    for table in ("scorecard_games", "scorecard_records"):
        assert [r for r in tables[table] if r["series_id"] == series[0].id] == series_1[table]
    assert events == {series[0].id: [first], series[1].id: [second], series[2].id: [third]}
    assert early not in events[series[1].id]  # first captured before series 2 began

    with _client(make_app, env) as client:
        listed = client.get("/v1/scorecards").json()["signals"][0]["series"]
        assert [s["id"] for s in listed] == [s.id for s in series]
        assert [s["current"] for s in listed] == [False, False, True]
        for s in series:
            page = client.get(f"/v1/scorecards/value_flags/series/{s.id}/records").json()
            assert {r["event"]["id"] for r in page["records"]} == set(events[s.id])


def test_signal_and_scoring_versions_agree() -> None:
    """Unpatched: a pull request that registers a new signal method version without a
    scoring version that embeds it fails here, not on every worker turn."""
    for signal in SIGNALS.values():
        current = registry.CURRENT[signal.scoring_method]
        assert signal.signal_version_of[current] == registry.CURRENT[signal.signal_method]
        versions = {v for (m, v) in registry.REGISTRY if m == signal.scoring_method}
        assert versions <= set(signal.signal_version_of)
        assert registry.get(signal.scoring_method).stored


def test_a_signal_bump_without_a_scoring_bump_is_refused(
    score_env: ScoreEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = score_env
    monkeypatch.setitem(registry.CURRENT, "value.best_vs_consensus", 2)
    with pytest.raises(builder.SeriesVersionMismatch):
        env.build(T0)
    with env.session_factory() as db:
        assert snapshot_tables(db) == {
            "scorecard_series": [],
            "scorecard_games": [],
            "scorecard_records": [],
        }
