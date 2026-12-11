"""F12 Open Scorecards: the builder beyond the "Done when" lines.

The pinned builder digest (the rules version), readiness, the queue, the closing rules,
the caps, errors, the back-off, the gates, what the builder may import and write, its
statement bound and the migration. No wall clock and no sleep: the provider clock moves.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import itertools
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import DateTime, bindparam, event, inspect, text

from oddvex_api.archive import capture as archive_capture
from oddvex_api.archive import view as archive_view
from oddvex_api.db import Base, ScorecardGame, ScorecardRecord, ScorecardSeries, make_engine
from oddvex_api.provenance import records as provenance_records
from oddvex_api.scorecards import builder
from oddvex_api.scorecards import signals as rules

from .conftest import SettingsFactory, _reset_external_database
from .scorecard_support import (
    FLAGGED_MONEYLINE,
    GOLDEN_LONG_CAPTURES,
    STEP,
    T0,
    ScoreEnv,
    builder_key,
    canonical,
    golden_fixture,
    golden_output,
    golden_settings,
    make_score_env,
    moneyline,
    rows_of,
    score_env,
    simple_game,
    snapshot_tables,
)
from .test_migrations_seed_openapi import _database_urls, alembic_config

__all__ = ["score_env"]

API = Path(__file__).resolve().parents[1]
SRC = API / "src" / "oddvex_api"
DATA = Path(__file__).parent / "scorecard_data"
DIGESTS = DATA / "builder_digests.json"


def _tick(env: ScoreEnv, at: Any) -> None:
    """Two captures 360 s apart ending at ``at``: the worker loop is on time."""
    env.capture(at - STEP)
    env.capture(at)


# ---------------------------------------------------------------- the rules version
def test_builder_output_matches_its_pinned_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The golden fixture's game and record rows (and the rule constants) are pinned per
    rules version. A change to what the builder records fails here until the rules version
    (or a method version) is bumped and a new entry pinned; CI refuses a changed or removed
    entry (``scripts/check_method_digests.py``). The builder holds (with its quotes) only
    the first flags it records: a game's flags beyond the cap are counted, never held."""
    held: list[object] = []

    @dataclasses.dataclass
    class CountedFirstFlag(builder._FirstFlag):
        def __post_init__(self) -> None:
            held.append(self.key)

    monkeypatch.setattr(builder, "_FirstFlag", CountedFirstFlag)
    env = make_score_env(golden_settings(f"sqlite:///{tmp_path / 'golden.db'}"))
    try:
        golden_fixture(env)
        with env.session_factory() as db:
            output = golden_output(db)
            games = {g.event_id: g for g in rows_of(db, ScorecardGame)}
            records = rows_of(db, ScorecardRecord)
    finally:
        env.engine.dispose()

    # What the fixture covers (so the digest is worth pinning).
    g1, g2, g3, g4 = (f"card_game_{n}" for n in (1, 2, 3, 4))
    assert [games[g].status for g in (g1, g2, g3, g4)] == ["scored"] * 4
    reasons = {(r.event_id, r.market, r.closing_reason) for r in records}
    assert (g1, "spread", "line_not_quoted_at_close") in reasons
    assert (g1, "spread", None) in reasons  # the second line, compared with the close
    assert (g1, "moneyline", None) in reasons  # gone by the close, still recorded
    assert (g2, "moneyline", "too_few_books_at_close") in reasons
    assert (g3, "moneyline", "no_closing_capture") in reasons
    assert not [r for r in records if r.event_id == g2 and r.market == "total"]
    assert games[g2].captures_read == 3  # the capture past the start reads upcoming
    assert games[g3].capture_gaps == 1 and games[g3].closing_captured_at is None
    assert games[g4].captures_read == rules.MAX_CAPTURES_PER_GAME
    assert games[g4].captures_skipped == GOLDEN_LONG_CAPTURES - rules.MAX_CAPTURES_PER_GAME
    assert not [r for r in records if r.event_id == g4 and r.market == "moneyline"]
    four = [r for r in records if r.event_id == g4]
    assert len(four) == rules.MAX_RECORDS_PER_GAME and games[g4].over_cap == 6
    assert len(held) == len(records)  # the 6 flags over g4's cap were never held
    # the cap keeps the first flags in capture order: lines -1.5 to -24.5
    assert [r.record["outputs"]["line"] for r in four] == [1.5 + k for k in range(24)]

    text_ = canonical(output)
    key = builder_key()
    pinned = json.loads(DIGESTS.read_text())
    readable = DATA / f"{key.replace(':', '.')}.json"
    assert key in pinned, f"no pinned builder digest for {key}"
    if pinned[key]["sha256"] != hashlib.sha256(text_.encode()).hexdigest():
        assert json.loads(readable.read_text()) == output  # a readable diff first
        pytest.fail(
            "builder output changed: bump rules_version (or a method version) and pin a "
            "new entry (python scripts/pin_method_vectors.py --builder)"
        )


def test_the_digest_check_refuses_a_changed_or_removed_builder_digest() -> None:
    sys.path.insert(0, str(API / "scripts"))
    try:
        import check_method_digests as check
    finally:
        sys.path.remove(str(API / "scripts"))
    base = {"value_flags:s1:c1:r1": {"sha256": "a"}}
    assert check.builder_problems(base, base) == []
    assert check.builder_problems(base, {**base, "value_flags:s1:c1:r2": {"sha256": "b"}}) == []
    assert check.builder_problems(base, {}) == ["builder value_flags:s1:c1:r1: removed"]
    assert check.builder_problems(base, {"value_flags:s1:c1:r1": {"sha256": "b"}}) != []
    assert check.BUILDER_RELATIVE.endswith("tests/scorecard_data/builder_digests.json")
    assert (API.parents[1] / check.BUILDER_RELATIVE) == DIGESTS


# ---------------------------------------------------------------- readiness
def test_no_record_while_the_provider_lists_the_game_as_upcoming(score_env: ScoreEnv) -> None:
    env = score_env
    env.build(T0)
    start = T0 + timedelta(hours=2)
    game = env.desk.add_game(start)
    env.desk.quote(game, "moneyline", FLAGGED_MONEYLINE)
    for k in (3, 2, 1):
        env.capture(start - k * STEP)
    # past its start, still listed upcoming, captured on time
    for hours in (1, 7, 30):
        _tick(env, start + timedelta(hours=hours))
        result = env.build()
        assert result.scored == result.no_live_capture == result.listed_upcoming == 0
    assert env.desk.lookups == []  # a game stuck upcoming is never looked up
    with env.session_factory() as db:
        assert snapshot_tables(db)["scorecard_games"] == []


def test_a_game_is_scored_after_its_final_or_the_deadline(score_env: ScoreEnv) -> None:
    env = score_env
    desk = env.desk
    env.build(T0)
    start = T0 + timedelta(hours=2)
    game = simple_game(env, start, final=None)  # live, not final
    assert env.build_all()[-1].scored == 0
    desk.finish(game, 100, 98)
    _tick(env, start + timedelta(hours=1))
    assert env.build().scored == 1

    later = start + timedelta(hours=5)
    unfinished = simple_game(env, later, final=None)  # never reported final
    relisted = simple_game(env, later + timedelta(minutes=30), final=None)
    desk.set_status(relisted, "upcoming")  # listed upcoming again after it was seen live
    _tick(env, later + timedelta(hours=71))
    assert sum(r.scored + r.listed_upcoming for r in env.build_all()) == 0
    _tick(env, later + timedelta(hours=73))
    env.build_all()
    with env.session_factory() as db:
        games = {g.event_id: g for g in rows_of(db, ScorecardGame)}
        records = {r.event_id: r for r in rows_of(db, ScorecardRecord)}
    assert games[game].status == "scored" and records[game].result == "won"
    assert games[unfinished].status == "scored" and games[unfinished].final_home is None
    assert records[unfinished].result is None
    assert games[relisted].status == "listed_upcoming" and relisted not in records


# ---------------------------------------------------------------- the queue
def test_stuck_upcoming_games_do_not_block_the_queue(score_env: ScoreEnv) -> None:
    env = score_env
    desk = env.desk
    env.build(T0)
    start = T0 + timedelta(hours=2)
    stuck = [desk.add_game(start) for _ in range(25)]
    for game in stuck:
        desk.quote(game, "moneyline", FLAGGED_MONEYLINE)
    env.capture(start - 2 * STEP)
    env.capture(start - STEP)
    final_start = start + timedelta(hours=6, minutes=30)
    final = simple_game(env, final_start)
    desk.lookups.clear()
    result = env.build()
    assert result.scored == 1 and result.records == 1
    assert desk.lookups == [final]  # one lookup; the stuck games are never looked up
    # 72 h after their last capture they are written, 20 a pass, with no lookup
    _tick(env, start + timedelta(hours=73))
    desk.lookups.clear()
    passes = env.build_all()
    assert [p.no_live_capture for p in passes[:2]] == [20, 5]
    assert desk.lookups == []
    with env.session_factory() as db:
        written = {g.event_id: g.status for g in rows_of(db, ScorecardGame)}
    assert all(written[g] == "no_live_capture" for g in stuck)


def test_final_without_score_does_not_hold_the_head(score_env: ScoreEnv) -> None:
    env = score_env
    desk = env.desk
    env.build(T0)
    start = T0 + timedelta(hours=2)
    games = [desk.add_game(start) for _ in range(11)]
    for game in games:
        desk.quote(game, "moneyline", FLAGGED_MONEYLINE)
    for k in (2, 1):
        env.capture(start - k * STEP)
    for game in games:
        desk.go_live(game)
    env.capture(start + timedelta(seconds=120))
    scored_one = games[-1]
    for game in games[:-1]:
        desk.final_without_score(game)
    desk.finish(scored_one, 100, 98)
    env.capture(start + timedelta(seconds=480))
    # Ten games final without a score ahead of it: three consecutive worker turns (the
    # clock moved on 120 s each) reach it, whatever the rotation's start.
    results = [env.build(start + timedelta(seconds=600 + 120 * turn)) for turn in range(3)]
    assert sum(r.scored for r in results) == 1
    assert all(r.lookups <= rules.MAX_FINAL_LOOKUPS_PER_PASS for r in results)
    with env.session_factory() as db:
        assert [g.event_id for g in rows_of(db, ScorecardGame)] == [scored_one]


# ---------------------------------------------------------------- closing rules
def test_a_changed_gap_setting_changes_no_record(make_settings: SettingsFactory) -> None:
    """``ODDVEX_SNAPSHOT_MAX_GAP_SECONDS`` changed between capture and build: the closing
    rule's 840 s is a constant, so every record is the same."""
    outputs = []
    for gap in (None, 600):
        env = make_score_env(make_settings())
        try:
            env.build(T0)
            start = T0 + timedelta(hours=2)
            game = env.desk.add_game(start)
            env.desk.quote(game, "moneyline", FLAGGED_MONEYLINE)
            for k in (3, 2, 1):
                env.capture(start - k * STEP)
            env.desk.go_live(game)
            env.capture(start - STEP + timedelta(seconds=800))  # within 840 s, not 600
            env.desk.finish(game, 100, 98)
            env.capture(start - STEP + timedelta(seconds=1160))
            settings = env.settings if gap is None else make_settings(snapshot_max_gap_seconds=gap)
            env.build(settings=settings)
            with env.session_factory() as db:
                tables = snapshot_tables(db)
                outputs.append((tables["scorecard_games"], tables["scorecard_records"]))
        finally:
            env.engine.dispose()
    assert outputs[0] == outputs[1]
    assert outputs[0][1][0]["clv"] is not None


# ---------------------------------------------------------------- caps
def test_a_full_series_takes_no_further_game(
    score_env: ScoreEnv, monkeypatch: pytest.MonkeyPatch, make_app: Any
) -> None:
    env = score_env
    monkeypatch.setattr(rules, "MAX_SERIES_RECORDS", rules.MAX_RECORDS_PER_GAME + 1)
    env.build(T0)
    simple_game(env, T0 + timedelta(hours=2), quotes=_two_flags())
    assert env.build().records == 2
    simple_game(env, T0 + timedelta(hours=4))
    result = env.build()
    assert result.scored == 0 and result.message is not None and "full" in result.message
    with env.session_factory() as db:
        assert len(rows_of(db, ScorecardGame)) == 1
    from fastapi.testclient import TestClient

    with TestClient(make_app(provider=env.desk)) as client:
        brief = client.get("/v1/scorecards").json()["signals"][0]["series"][0]
    assert brief["full"] is True


def _two_flags() -> list[Any]:
    """Moneyline quotes flagging both sides (summit home, kestrel away)."""
    return [
        ("northline", "open", 30, moneyline(-110, -110)),
        ("cardinal", "open", 30, moneyline(-110, -110)),
        ("summit", "open", 30, moneyline(105, -125)),
        ("kestrel", "open", 30, moneyline(-125, 105)),
    ]


def test_at_max_series_the_pass_exits_1_and_writes_nothing(score_env: ScoreEnv) -> None:
    env = score_env
    with env.session_factory() as db:
        for n in range(rules.MAX_SERIES):
            db.add(
                ScorecardSeries(
                    signal="value_flags",
                    provider=f"other_{n}",
                    signal_method="value.best_vs_consensus",
                    signal_version=1,
                    scoring_method="scorecard.value_flag",
                    scoring_version=1,
                    rules_version=1,
                    started_at=T0,
                )
            )
        db.commit()
        before = snapshot_tables(db)
    result = env.build(T0)
    assert result.exit_code == 1
    with env.session_factory() as db:
        assert snapshot_tables(db) == before


def test_retention_under_four_days_exits_2(
    score_env: ScoreEnv, make_settings: SettingsFactory
) -> None:
    env = score_env
    result = env.build(T0, settings=make_settings(snapshot_retention_days=3))
    assert result.exit_code == 2 and result.message is not None
    with env.session_factory() as db:
        assert snapshot_tables(db)["scorecard_series"] == []


# ---------------------------------------------------------------- errors
def test_a_game_whose_capture_is_not_covered_is_written_error(
    score_env: ScoreEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = score_env
    env.build(T0)
    game = simple_game(env, T0 + timedelta(hours=2))
    original = archive_view.ArchiveView.coverage

    def gap(self: Any, event_id: str) -> Any:
        found = original(self, event_id)
        return dataclasses.replace(found, status="archive_gap")

    monkeypatch.setattr(builder.ArchiveView, "coverage", gap)
    assert env.build().errors == 1
    with env.session_factory() as db:
        [row] = rows_of(db, ScorecardGame)
    assert (row.event_id, row.status, row.error) == (game, "error", "coverage_archive_gap")
    assert row.record_count == 0


def test_a_flag_whose_calculation_refuses_is_counted_and_the_rest_written(
    score_env: ScoreEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = score_env
    env.build(T0)
    simple_game(env, T0 + timedelta(hours=2), quotes=_two_flags())
    calls = {"n": 0}
    real_run = provenance_records.Recorder.run

    def refusing(self: Any, method: str, name: str, inputs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("refused")
        return real_run(self, method, name, inputs)

    monkeypatch.setattr(builder.Recorder, "run", refusing)
    result = env.build()
    assert result.scored == 1 and result.records == 1
    with env.session_factory() as db:
        [game] = rows_of(db, ScorecardGame)
    assert game.flag_errors == 1 and game.record_count == 1


def test_an_edge_that_rounds_to_zero_is_stored(score_env: ScoreEnv) -> None:
    env = score_env
    env.build(T0)
    quotes = [
        ("northline", "open", 30, moneyline(101, -260)),
        ("cardinal", "open", 30, moneyline(126, -110)),
        ("summit", "open", 30, moneyline(131, -200)),
    ]
    simple_game(env, T0 + timedelta(hours=2), quotes=quotes)
    assert env.build().scored == 1
    with env.session_factory() as db:
        [record] = rows_of(db, ScorecardRecord, outcome_key="home")
    # a positive edge below 5e-7 rounds to 0.0 and is still a flag, stored as computed
    assert record.edge == 0.0 and record.sportsbook_id == "summit"
    assert record.consensus_probability == 0.432901


# ---------------------------------------------------------------- back-off and gates
@pytest.mark.parametrize(
    ("max_gap", "interval", "builds"),
    [(840, 421, False), (840, 420, True), (840, 401, True), (1000, 501, False), (1000, 500, True)],
)
def test_the_builder_backs_off_only_when_p01_no_longer_tolerates_a_missed_capture(
    make_settings: SettingsFactory, max_gap: int, interval: int, builds: bool
) -> None:
    """The back-off limit is half of P0.1's gap limit (420 s at the default 840 s), read
    from the setting: up to it, P0.1 tolerates one missed capture and the builder runs."""
    env = make_score_env(make_settings(snapshot_max_gap_seconds=max_gap))
    try:
        env.build(T0)
        start = T0 + timedelta(hours=2)
        simple_game(env, start)
        env.capture(start + timedelta(seconds=480 + interval))
        result = env.build()
        assert result.exit_code == 0
        assert result.scored == (1 if builds else 0)
        if not builds:
            assert result.message is not None and "slow" in result.message
    finally:
        env.engine.dispose()


def test_the_back_off_limit_is_where_two_capture_intervals_pass_p01s_gap_limit(
    make_settings: SettingsFactory,
) -> None:
    """For a worker loop of period P, odds captures fall every ``ceil((interval - slack) /
    P)`` turns (P0.1's due rule). The builder backs off exactly when two such intervals
    would pass P0.1's gap limit (where P0.1's documentation stops counting a missed capture
    as tolerated), for every worker turn from 60 to 300 s. It checks where the limit sits
    (a hard-coded 400 s fails it from P = 134 s), not that P0.1 records no gap: P0.1
    retries a failed capture on the next turn, so P0.1 itself may have none."""
    settings = make_settings()
    limit = builder.backoff_limit_seconds(settings)
    due = settings.snapshot_odds_interval_seconds - archive_capture.INTERVAL_SLACK_SECONDS
    for period in range(60, 301):
        turns = -(-due // period)  # captures fall this many turns apart
        interval = turns * period
        two_intervals_within_gap_limit = 2 * interval <= settings.snapshot_max_gap_seconds
        assert (interval > limit) == (not two_intervals_within_gap_limit), period


def _built(result: builder.PassResult) -> bool:
    """Whether the pass got past the gates (an empty queue then gives no message)."""
    return result.message is None


def test_the_alarm_fires_only_when_no_pass_has_built_for_three_hours(
    score_env: ScoreEnv,
) -> None:
    """Slow intervals only skip turns (exit 0), however many in a row, while one interval
    of the last three hours was short. Exit 3 comes once every capture of those three hours
    came over the limit after the one before; its line names the time since which no pass
    has built, and no pass has. One short interval (as when P0.1 forces an odds capture with
    the hourly props capture) scores the waiting game and clears the alarm."""
    env = score_env
    env.build(T0)
    start = T0 + timedelta(hours=2)
    simple_game(env, start)
    last_short = start + timedelta(seconds=480)  # 360 s after the capture before it
    at = last_short
    window = timedelta(hours=rules.BACKOFF_ALERT_HOURS)
    slow: list[builder.PassResult] = []
    for _ in range(40):  # 40 x 500 s = 5.6 hours of slow captures
        at += timedelta(seconds=500)
        env.capture(at)
        result = env.build()
        slow.append(result)
        assert result.scored == 0 and not _built(result)
        assert result.capture_interval == 500
        if at - window <= last_short:  # the short interval still ends in the window
            assert result.exit_code == 0 and "nothing built this turn" in (result.message or "")
        else:
            assert result.exit_code == rules.BACKOFF_EXIT_CODE == 3
    alarms = [r for r in slow if r.exit_code == rules.BACKOFF_EXIT_CODE]
    assert len(alarms) == 19 and slow[-19:] == alarms  # from 3 h on, every pass
    # the window's first capture, 500 s after the short interval: nothing built since
    idle_since = last_short + timedelta(seconds=500)
    for alarm in alarms:
        message = alarm.message or ""
        assert "last 3 hours" in message and "96 hours" in message
        assert "no pass has built since " in message
    assert f"no pass has built since {idle_since:%Y-%m-%d %H:%M} UTC" in (alarms[0].message or "")
    at += timedelta(seconds=200)  # a short interval, such as the props-forced capture
    env.capture(at)
    result = env.build()
    assert result.exit_code == 0 and result.scored == 1
    assert result.capture_interval == 200
    assert "Latest odds capture interval 200 s." in result.line()
    at += timedelta(seconds=500)  # slow again, with a short interval in the window
    env.capture(at)
    result = env.build()
    assert result.exit_code == 0 and "nothing built this turn" in (result.message or "")


@pytest.mark.parametrize(
    ("period", "alarms"), [(120, False), (141, False), (160, False), (150, True)]
)
def test_the_alarm_follows_p01s_capture_schedule_with_props_due(
    score_env: ScoreEnv, period: int, alarms: bool
) -> None:
    """The reviewer's reproduction on P0.1's real, unforced ``capture_pass`` and a moving
    clock: props fall due every hour and force an odds capture with them. At a 141 or
    160 s turn the capture intervals are mostly over 420 s, but the props-forced capture
    ends a short one every hour, the builder builds in the turns after it, and no pass
    exits 3 (the former rule, three slow intervals in a row, exited 3 on most turns). At
    150 s the props capture always falls on a turn where odds are due anyway, no interval is
    short, no pass builds, and from three hours on every pass exits 3. Whenever a pass
    exits 3, no pass has built since the time it names."""
    env = score_env
    turn = timedelta(seconds=period)
    at = T0
    history: list[tuple[datetime, builder.PassResult]] = []
    for _ in range(int(5 * 3600 / period)):
        env.desk.current = at
        archive_capture.capture_pass(env.engine, env.desk, env.settings)
        history.append((at, env.build()))
        at += turn
    exits = {result.exit_code for _, result in history}
    built = [when for when, result in history if _built(result)]
    assert exits <= {0, rules.BACKOFF_EXIT_CODE}
    backed_off = sum(not _built(result) for _, result in history)
    if period > 140:  # the loop is slow: most intervals are over the limit
        assert backed_off > len(history) // 2, backed_off
    if not alarms:
        assert exits == {0}
        hours = [T0 + timedelta(hours=h) for h in range(6)]
        for begin, end in itertools.pairwise(hours):  # a build every hour
            assert any(begin <= when < end for when in built), (period, begin)
    else:
        assert rules.BACKOFF_EXIT_CODE in exits
        assert all(when < T0 + timedelta(minutes=10) for when in built)
    for when, result in history:
        if result.exit_code != rules.BACKOFF_EXIT_CODE:
            continue
        assert when >= T0 + timedelta(hours=rules.BACKOFF_ALERT_HOURS)
        named = (result.message or "").split("no pass has built since ")[1][:16]
        since = datetime.strptime(named, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
        assert not any(since <= b <= when for b in built), (period, when)


def test_the_documents_describe_the_alarm_the_code_raises() -> None:
    """f12.md and the server README say what the slow-loop line and exit 3 mean as the code
    has it: the builder still builds after a short interval, P0.1 may have no gap, and exit
    3 means no pass built for ``BACKOFF_ALERT_HOURS``; never that nothing is scored while
    the loop is slow."""
    root = API.parents[1]
    for path in (root / "docs/features/f12.md", root / "infrastructure/hostinger/README.md"):
        text = " ".join(path.read_text().split())
        flat = text.lower()
        assert f"every odds capture of the last {rules.BACKOFF_ALERT_HOURS} hours" in flat, path
        assert "no pass has built since" in flat, path
        assert "p0.1 itself may record no gap" in flat or "p0.1 may still record no gap" in flat, (
            path
        )
        assert "props capture" in flat, path
        assert "Latest odds capture interval N s." in text, path
        for untrue in ("no game is scored while", "nothing is being scored", "p0.1 timing problem"):
            assert untrue not in flat, (path, untrue)


def test_with_the_flag_off_a_pass_reads_one_flag_and_writes_nothing(
    score_env: ScoreEnv,
) -> None:
    env = score_env
    env.set_flag("open_scorecards", False)
    statements: list[str] = []

    def record(*args: Any) -> None:
        statements.append(str(args[2]))

    built: list[str] = []
    event.listen(env.engine, "before_cursor_execute", record)
    try:
        result = builder.run_pass(
            env.engine, env.settings, lambda: built.append("x") or env.desk, env.desk.name
        )
    finally:
        event.remove(env.engine, "before_cursor_execute", record)
    assert result.message == builder.OFF_MESSAGE and result.exit_code == 0
    assert len(statements) == 1 and "feature_flags" in statements[0]
    assert built == []  # no provider is built
    env.set_flag("open_scorecards", True)
    env.set_flag("snapshot_archive", False)
    result = env.build(T0)
    assert result.message == builder.ARCHIVE_OFF_MESSAGE
    with env.session_factory() as db:
        assert snapshot_tables(db)["scorecard_series"] == []


# ---------------------------------------------------------------- what it may touch
def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def _names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }


def test_builder_reads_prices_only_through_the_archive_view() -> None:
    archive_models = {"ArchivedEvent", "ArchivedOdds", "ArchivedProp", "ArchivedStatus"}
    for path in (SRC / "scorecards").glob("*.py"):
        names = _names(path)
        assert not names & archive_models, path.name
        assert "get_odds" not in names or path.name == "builder.py", path.name
    builder_source = (SRC / "scorecards" / "builder.py").read_text()
    tree = ast.parse(builder_source)
    odds_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get_odds"
    ]
    # the one call is on the ArchiveView, never on the provider
    assert len(odds_calls) == 1
    assert isinstance(odds_calls[0].func.value, ast.Name) and odds_calls[0].func.value.id == "view"


def test_only_the_builder_writes_scorecard_rows() -> None:
    models = {"ScorecardSeries", "ScorecardGame", "ScorecardRecord"}
    writers = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in models
            ) or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("insert", "update", "delete")
                and node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in models
            ):
                writers.append(path.relative_to(SRC).as_posix())
    assert sorted(set(writers)) == ["scorecards/builder.py"]


def test_build_script_does_not_import_the_app() -> None:
    script = API / "scripts" / "build_scorecards.py"
    imported = _imports(script)
    assert "oddvex_api.main" not in imported
    assert not [name for name in imported if name.endswith("router")]
    for name in imported:
        assert not name.startswith("oddvex_api.api"), name


def test_build_script_builds_the_provider_as_the_app_does(make_settings: SettingsFactory) -> None:
    sys.path.insert(0, str(API / "scripts"))
    try:
        import build_scorecards
    finally:
        sys.path.remove(str(API / "scripts"))
    from oddvex_api.main import build_provider

    settings = make_settings()
    built = build_scorecards.make_provider(settings)
    app_built = build_provider(settings)
    assert type(built) is type(app_built) and built.name == app_built.name
    assert build_scorecards.provider_name(settings) == app_built.name
    assert [(b.id, b.key, b.name) for b in built.list_sportsbooks()] == [
        (b.id, b.key, b.name) for b in app_built.list_sportsbooks()
    ]


def test_build_script_exits_0_with_the_flag_off(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    sys.path.insert(0, str(API / "scripts"))
    try:
        import build_scorecards
    finally:
        sys.path.remove(str(API / "scripts"))
    settings = make_settings()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    monkeypatch.setattr(build_scorecards, "get_settings", lambda: settings)
    assert build_scorecards.main([]) == 0
    assert capsys.readouterr().out.strip() == builder.OFF_MESSAGE


# ---------------------------------------------------------------- statement bound
def test_at_most_12_statements_per_pregame_capture_read(score_env: ScoreEnv) -> None:
    env = score_env
    env.build(T0)
    simple_game(env, T0 + timedelta(hours=2), captures=3)
    simple_game(env, T0 + timedelta(hours=6), captures=13)
    counts = []
    for _ in range(2):
        statements: list[str] = []

        def record(*args: Any, into: list[str] = statements) -> None:
            into.append(str(args[2]))

        event.listen(env.engine, "before_cursor_execute", record)
        try:
            assert env.build().scored == 1
        finally:
            event.remove(env.engine, "before_cursor_execute", record)
        counts.append(len(statements))
    per_capture = (counts[1] - counts[0]) / 10
    assert per_capture <= 12, counts


# ---------------------------------------------------------------- the migration
REVISION = "0023"


def test_0023_creates_tables_only_and_follows_one_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    revision = script.get_revision(REVISION)
    assert revision is not None and isinstance(revision.down_revision, str)
    source = Path(revision.path).read_text()
    assert source.count("op.create_table(") == 3
    for forbidden in ("op.alter_column", "op.add_column", "op.drop_column", "batch_alter"):
        assert forbidden not in source


@pytest.mark.parametrize("backend", _database_urls())
def test_upgrade_to_0023_with_existing_data_then_downgrade(backend: str, tmp_path: Path) -> None:
    """Existing rows are untouched, the triggers exist after the upgrade and refuse
    changes, and the downgrade drops the three tables (and on PostgreSQL the function)."""
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'upgrade_0023.db'}"
    else:
        url = backend
        _reset_external_database(url)
    config = alembic_config(url)
    before = ScriptDirectory.from_config(config).get_revision(REVISION).down_revision  # type: ignore[union-attr]
    assert isinstance(before, str)
    command.upgrade(config, before)
    engine = make_engine(url)
    stamp = T0
    at = bindparam("at", type_=DateTime(timezone=True))
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (id, email, password_hash, display_name, role, "
                "is_active, age_confirmed_at, created_at, token_version, plan, status, "
                "search_key) VALUES (:id, 'old@example.test', 'x', 'Old', 'user', :active, "
                ":at, :at, 0, 'free', 'active', 'old')"
            ).bindparams(at),
            {"id": "u" * 32, "active": True, "at": stamp},
        )
    tables_before = set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        counts_before = {
            t: connection.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in ("users",)
        }
    engine.dispose()

    command.upgrade(config, REVISION)
    engine = make_engine(url)
    assert set(inspect(engine).get_table_names()) == tables_before | {
        "scorecard_series",
        "scorecard_games",
        "scorecard_records",
    }
    with engine.connect() as connection:
        for table, count in counts_before.items():
            assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == count
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO scorecard_series (signal, provider, signal_method, "
                "signal_version, scoring_method, scoring_version, rules_version, started_at) "
                "VALUES ('value_flags', 'synthetic', 'value.best_vs_consensus', 1, "
                "'scorecard.value_flag', 1, 1, :at)"
            ).bindparams(at),
            {"at": stamp},
        )
    for statement in (
        "UPDATE scorecard_series SET rules_version = 2",
        "DELETE FROM scorecard_series",
    ):
        with pytest.raises(Exception, match="append-only"), engine.begin() as connection:
            connection.execute(text(statement))
    engine.dispose()

    command.upgrade(config, "head")
    engine = make_engine(url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert diff == [], diff
    engine.dispose()

    command.downgrade(config, before)
    engine = make_engine(url)
    assert set(inspect(engine).get_table_names()) == tables_before
    if engine.dialect.name == "postgresql":
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT count(*) FROM pg_proc WHERE proname = 'scorecard_append_only'")
                ).scalar()
                == 0
            )
    engine.dispose()
