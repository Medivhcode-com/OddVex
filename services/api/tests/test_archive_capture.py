"""Capture passes: the flag, intervals, dedupe, tombstones, scope, the cap, failures, the
append-only guard, data-mode isolation, the lock and the script."""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import IntegrityError

from oddvex_api.archive import capture as capture_module
from oddvex_api.archive.capture import (
    ADVISORY_LOCK_KEY,
    LIVE_GRACE_HOURS,
    PROP_REFRESH_HOURS,
    UPCOMING_GRACE_HOURS,
    PassReport,
    RunSummary,
    StatusRecord,
    archive_bytes,
    capture_pass,
    capture_props,
    capture_status,
    in_scope,
    new_run,
)
from oddvex_api.archive.guard import ArchiveIsAppendOnly
from oddvex_api.archive.prune import prune_archive
from oddvex_api.archive.service import archived_odds, archived_props
from oddvex_api.archive.view import coverage_at, prop_lookback, props_max_gap_seconds
from oddvex_api.config import Settings
from oddvex_api.db import (
    ARCHIVE_MODELS,
    ArchivedEvent,
    ArchivedOdds,
    ArchivedProp,
    ArchivedStatus,
    SnapshotRun,
)
from oddvex_api.flags import service as flags
from oddvex_api.providers import Event, OddsSnapshot, PropOffer

from .archive_support import (
    API_ROOT,
    LIVE,
    OTHER_PREGAME,
    PREGAME,
    T0,
    ArchiveEnv,
    archive_env,
    capture_script,
    enable_archive,
    set_quotes,
)
from .conftest import EXTERNAL_DATABASE_URL
from .fakes import ControlledProvider, moneyline

__all__ = ["archive_env"]


def count(env: ArchiveEnv, model: Any, *where: Any) -> int:
    with env.session_factory() as db:
        return int(db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def total_rows(env: ArchiveEnv) -> int:
    return sum(count(env, model) for model in ARCHIVE_MODELS)


def test_nothing_is_written_while_the_flag_is_off(archive_env: ArchiveEnv) -> None:
    env = archive_env
    enable_archive(env.session_factory, False)
    report = env.capture(T0)
    assert report.enabled is False and (report.odds, report.props, report.prune) == (
        None,
        None,
        None,
    )
    with env.session_factory() as db:
        record = StatusRecord(
            provider="synthetic",
            provider_id="x",
            fetched_at=T0,
            event_id=PREGAME,
            kind="lineup",
            status="expected",
            source="Fictional Lineup Desk",
        )
        assert capture_status(db, env.provider, env.settings, [record]) is None
    assert total_rows(env) == 0


def test_capture_waits_for_its_interval_less_the_slack(archive_env: ArchiveEnv) -> None:
    env = archive_env
    first = env.capture(T0, force=False)
    assert first.odds is not None and first.props is not None and first.prune is not None
    assert first.odds.events_in_scope == 32 and first.odds.rows_written > 32
    # 240 s later (two worker turns): nothing is due, no run row is written.
    runs = count(env, SnapshotRun)
    early = env.capture(T0 + timedelta(seconds=240), force=False)
    assert (early.odds, early.props, early.prune) == (None, None, None)
    assert count(env, SnapshotRun) == runs
    # 350 s later: within the 15 s slack of the 360 s interval, so odds and props (360 s
    # in these tests) are captured.
    late = env.capture(T0 + timedelta(seconds=350), force=False)
    assert late.odds is not None and late.odds.status == "ok"
    assert late.props is not None and late.props.status == "ok"
    assert late.prune is None  # hourly


def _open_props_without_an_event_row(env: ArchiveEnv) -> int:
    """Open prop rows whose game has no event row of the same capture time."""
    with env.session_factory() as db:
        held = set(db.execute(select(ArchivedEvent.event_id, ArchivedEvent.captured_at)).tuples())
        offers = db.execute(
            select(ArchivedProp.event_id, ArchivedProp.captured_at).where(
                ArchivedProp.status != "unavailable"
            )
        ).tuples()
        return sum(1 for offer in offers if offer not in held)


def test_when_props_are_due_the_pass_captures_odds_too(archive_env: ArchiveEnv) -> None:
    """A props capture never runs without the odds capture of its pass (review round 5):
    a pass in which the props interval has passed and the odds interval has not captures
    odds as well, first, so every open prop row has its game's event row of the same
    capture time. The next odds capture is then counted from that one."""
    env = archive_env
    env.settings = env.settings.model_copy(update={"snapshot_props_interval_seconds": 3600})
    first = env.capture(T0, force=False)
    assert first.odds is not None and first.props is not None
    before_the_hour = env.capture(T0 + timedelta(seconds=3400), force=False)
    assert before_the_hour.odds is not None and before_the_hour.props is None
    # 200 s later the props are due (an hour since T0) and the odds are not (200 s).
    hour = T0 + timedelta(seconds=3600)
    report = env.capture(hour, force=False)
    assert report.props is not None and report.props.status == "ok"
    assert report.odds is not None and report.odds.status == "ok"
    assert report.odds.events_in_scope == report.props.events_in_scope > 0
    assert count(env, ArchivedEvent, ArchivedEvent.captured_at == hour) > 0
    assert _open_props_without_an_event_row(env) == 0
    # The odds interval now runs from that capture.
    early = env.capture(hour + timedelta(seconds=240), force=False)
    assert (early.odds, early.props) == (None, None)
    late = env.capture(hour + timedelta(seconds=360), force=False)
    assert late.odds is not None and late.props is None


def test_a_props_capture_takes_only_the_games_its_odds_capture_holds(
    archive_env: ArchiveEnv,
) -> None:
    """``capture_props`` itself stores an offer only for a game with an event row of the
    same capture time. Called on its own, with no odds capture at that time, it has no
    game: it stores no open offer (the offers stored before are tombstoned, as for games
    that left scope). The pass never calls it that way."""
    env = archive_env
    first = env.capture(T0)
    assert first.props is not None and first.props.rows_written > 0
    later = T0 + timedelta(seconds=360)
    env.provider.current = later
    with env.session_factory() as db:
        events = in_scope(env.provider, later, env.settings)
        assert events
        run = capture_props(db, env.provider, env.settings, later, events)
        db.commit()
        assert run.events_in_scope == 0
    assert count(env, ArchivedEvent, ArchivedEvent.captured_at == later) == 0
    assert count(env, ArchivedProp, ArchivedProp.captured_at == later) > 0
    assert (
        count(
            env,
            ArchivedProp,
            ArchivedProp.captured_at == later,
            ArchivedProp.status != "unavailable",
        )
        == 0
    )
    assert _open_props_without_an_event_row(env) == 0


def test_a_read_that_straddles_a_captures_commit_answers_from_one_capture(
    archive_env: ArchiveEnv,
) -> None:
    """Review round 5, a remark. A read as of "now" is several statements, and a capture
    can commit between two of them. The coverage read looked for the game's row first
    and for the covering capture second: with a capture committed in between, the row
    was the older capture's and the covering capture the new one, and a game in scope
    answered ``not_captured`` for that request. It now reads the covering capture first,
    so the answer is the new capture's, whole."""
    env = archive_env
    env.capture(T0)
    now = T0 + timedelta(seconds=360)
    with env.session_factory() as db:
        statements = 0
        real_scalar, real_scalars = db.scalar, db.scalars

        def capture_before_the_second_statement() -> None:
            nonlocal statements
            statements += 1
            if statements == 2:
                report = env.capture(now)  # on its own connection, committed
                assert report.odds is not None and report.odds.status == "ok"

        def scalar(*args: Any, **kwargs: Any) -> Any:
            capture_before_the_second_statement()
            return real_scalar(*args, **kwargs)

        def scalars(*args: Any, **kwargs: Any) -> Any:
            capture_before_the_second_statement()
            return real_scalars(*args, **kwargs)

        db.scalar, db.scalars = scalar, scalars  # type: ignore[method-assign]
        coverage = coverage_at(
            db, env.provider.name, PREGAME, now, env.settings, cutoffs=(None, None)
        )
        assert statements == 2
    assert (coverage.status, coverage.captured_at) == ("captured", now)


def test_an_unchanged_quote_is_not_written_again_and_a_vanished_one_is_tombstoned(
    archive_env: ArchiveEnv,
) -> None:
    env = archive_env
    p = env.provider
    p.set_odds(
        PREGAME,
        "moneyline",
        [
            ("northline", "open", 30, moneyline(-120, 100)),
            ("summit", "open", 30, moneyline(-125, 105)),
        ],
    )
    env.capture(T0)
    where = (ArchivedOdds.event_id == PREGAME, ArchivedOdds.market == "moneyline")
    assert count(env, ArchivedOdds, *where) == 2
    # Same prices and the same last_updated (30 s + 360 s old now): nothing new. The
    # summit quote is gone: one tombstone row.
    p.set_odds(PREGAME, "moneyline", [("northline", "open", 390, moneyline(-120, 100))])
    second = env.capture(T0 + timedelta(seconds=360))
    assert second.odds is not None and second.odds.rows_unchanged > 0
    with env.session_factory() as db:
        rows = db.execute(
            select(
                ArchivedOdds.sportsbook_id,
                ArchivedOdds.status,
                ArchivedOdds.outcomes,
                ArchivedOdds.captured_at,
            )
            .where(*where)
            .order_by(ArchivedOdds.captured_at, ArchivedOdds.sportsbook_id)
        ).all()
    assert [(r.sportsbook_id, r.status, r.captured_at) for r in rows] == [
        ("northline", "open", T0),
        ("summit", "open", T0),
        ("summit", "unavailable", T0 + timedelta(seconds=360)),
    ]
    assert rows[-1].outcomes == []
    # A tombstone is written once; northline is still unchanged (750 s old).
    p.set_odds(PREGAME, "moneyline", [("northline", "open", 750, moneyline(-120, 100))])
    env.capture(T0 + timedelta(seconds=720))
    assert count(env, ArchivedOdds, *where, ArchivedOdds.sportsbook_id == "northline") == 1
    assert count(env, ArchivedOdds, *where, ArchivedOdds.sportsbook_id == "summit") == 2
    # A changed price is written.
    p.set_odds(PREGAME, "moneyline", [("northline", "open", 30, moneyline(-118, 100))])
    env.capture(T0 + timedelta(seconds=1080))
    assert count(env, ArchivedOdds, *where, ArchivedOdds.sportsbook_id == "northline") == 2


def test_the_natural_key_admits_one_row_per_key_and_capture_time(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.capture(T0)
    with env.session_factory() as db:
        row = db.scalars(select(ArchivedOdds).limit(1)).one()
        values = {
            c: getattr(row, c)
            for c in (
                "run_id",
                "captured_at",
                "provider",
                "provider_id",
                "fetched_at",
                "event_id",
                "market",
                "sportsbook_id",
                "status",
                "last_updated",
                "outcomes",
            )
        }
    with env.session_factory() as db, pytest.raises(IntegrityError):
        db.execute(insert(ArchivedOdds), [values])
        db.commit()


def test_final_events_are_not_captured(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.provider.finish(PREGAME, 3, 2)
    report = env.capture(T0)
    assert report.odds is not None and report.odds.events_in_scope == 31
    assert count(env, ArchivedEvent, ArchivedEvent.event_id == PREGAME) == 0
    assert count(env, ArchivedOdds, ArchivedOdds.event_id == PREGAME) == 0
    with env.session_factory() as db:
        statuses = set(db.scalars(select(ArchivedEvent.status).distinct()))
    assert statuses <= {"upcoming", "live"}


def test_capture_stops_at_the_storage_cap_and_the_prune_goes_on(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.capture(T0)
    rows = count(env, ArchivedOdds)
    env.settings = env.settings.model_copy(update={"snapshot_max_bytes": 1})
    env.provider.current = T0 + timedelta(hours=2)
    report = capture_pass(env.engine, env.provider, env.settings, force=True)
    assert report.full is True
    assert (
        report.odds is not None
        and report.odds.status == "skipped_full"
        and report.odds.rows_written == 0
    )
    assert report.props is not None and report.props.status == "skipped_full"
    assert report.prune is not None and report.prune.status == "ok"
    assert count(env, ArchivedOdds) == rows


def test_capture_resumes_once_the_prune_brings_the_archive_under_the_cap(
    archive_env: ArchiveEnv,
) -> None:
    """The cap counts the rows the archive holds, not the size of its files. On PostgreSQL
    a delete followed by a plain VACUUM (what autovacuum does) leaves the files as large as
    before, so a cap measured on file size would never release after the prune."""
    env = archive_env
    for offset in (0, 360, 720):
        set_quotes(env.provider, offset)
        report = env.capture(T0 + timedelta(seconds=offset))
        assert report.odds is not None and report.odds.status == "ok"
    with env.session_factory() as db:
        full_at = archive_bytes(db)
    env.settings = env.settings.model_copy(update={"snapshot_max_bytes": full_at})
    report = env.capture(T0 + timedelta(seconds=1080))
    assert report.full is True
    assert report.odds is not None and report.odds.status == "skipped_full"
    # Eight days on, the prune removes the full-resolution rows of every game.
    env.provider.current = T0 + timedelta(days=8)
    pruned = prune_archive(env.engine, env.provider, env.settings, force=True)
    assert pruned is not None and pruned.status == "ok" and pruned.rows_deleted > 0
    if env.engine.dialect.name == "postgresql":
        with env.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            for model in ARCHIVE_MODELS:
                c.execute(text(f"VACUUM {model.__tablename__}"))
    with env.session_factory() as db:
        assert archive_bytes(db) < full_at
    report = env.capture(T0 + timedelta(days=8, seconds=360))
    assert report.full is False
    assert report.odds is not None and report.odds.status == "ok"
    assert report.odds.rows_written > 0


class BrokenProvider(ControlledProvider):
    """Raises part-way through an odds pass, after other events were read."""

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        if event_id == PREGAME and market == "total":
            raise ConnectionError("feed dropped (text that must not be stored)")
        return super().get_odds(event_id, market)


def test_a_failed_pass_is_recorded_and_leaves_no_partial_rows(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.provider = BrokenProvider()
    report = env.capture(T0)
    assert report.failed and report.odds is not None and report.odds.status == "failed"
    assert report.props is None and report.prune is None  # the pass stops at the failure
    assert count(env, ArchivedOdds) == count(env, ArchivedEvent) == 0
    with env.session_factory() as db:
        (run,) = db.scalars(select(SnapshotRun)).all()
    assert (run.kind, run.status, run.detail) == ("odds", "failed", {"error": "ConnectionError"})
    # The next turn tries again: a failed run does not count as a capture.
    env.provider = ControlledProvider(T0 + timedelta(seconds=120))
    again = capture_pass(env.engine, env.provider, env.settings)
    assert again.odds is not None and again.odds.status == "ok"


def test_archive_rows_cannot_be_updated_or_deleted_through_the_orm(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.capture(T0)
    for model in (ArchivedOdds, ArchivedEvent, ArchivedProp, SnapshotRun):
        with env.session_factory() as db:
            row = db.scalars(select(model).limit(1)).one()
            if model is SnapshotRun:
                row.rows_written = 0
            else:
                row.provider_id = "changed"
            with pytest.raises(ArchiveIsAppendOnly):
                db.commit()
        with env.session_factory() as db:
            db.delete(db.scalars(select(model).limit(1)).one())
            with pytest.raises(ArchiveIsAppendOnly):
                db.commit()
    with env.session_factory() as db:
        capture_status(
            db,
            env.provider,
            env.settings,
            [
                StatusRecord(
                    provider="synthetic",
                    provider_id="x",
                    fetched_at=T0,
                    event_id=PREGAME,
                    kind="news",
                    status="reported",
                    source="Fictional Wire",
                )
            ],
        )
        status = db.scalars(select(ArchivedStatus)).one()
        status.status = "unknown"
        with pytest.raises(ArchiveIsAppendOnly):
            db.commit()


class ReplayNamedProvider(ControlledProvider):
    name = "replay"
    data_mode = "replay"


def test_rows_of_another_provider_are_invisible(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.provider = ReplayNamedProvider()
    report = env.capture(T0)
    assert report.odds is not None and report.odds.status == "ok"
    synthetic = ControlledProvider(T0 + timedelta(seconds=60))
    with env.session_factory() as db:
        seen = archived_odds(
            db, synthetic, env.settings, PREGAME, "moneyline", T0 + timedelta(seconds=60)
        )
        assert seen.coverage.status == "not_captured" and seen.quotes == []
        mine = archived_odds(
            db, env.provider, env.settings, PREGAME, "moneyline", T0 + timedelta(seconds=60)
        )
        assert mine.coverage.status == "captured" and mine.quotes and mine.data_mode == "replay"
    # And the synthetic provider's own captures start from nothing: no dedupe against
    # the other provider's rows.
    synthetic_report = capture_pass(env.engine, synthetic, env.settings, force=True)
    assert synthetic_report.odds is not None
    assert synthetic_report.odds.rows_unchanged == 0


@pytest.mark.skipif(not EXTERNAL_DATABASE_URL, reason="the advisory lock exists on PostgreSQL only")
def test_two_passes_never_overlap_on_postgresql(archive_env: ArchiveEnv) -> None:
    env = archive_env
    with env.engine.connect() as holder:
        assert holder.execute(
            text("SELECT pg_try_advisory_lock(:k)"), {"k": ADVISORY_LOCK_KEY}
        ).scalar()
        report = env.capture(T0)
        assert report.locked is True and report.odds is None
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY})
        holder.commit()
    assert total_rows(env) == 0
    assert env.capture(T0).odds is not None


@pytest.mark.skipif(not EXTERNAL_DATABASE_URL, reason="the advisory lock exists on PostgreSQL only")
def test_a_pass_whose_database_session_was_ended_returns_without_a_traceback(
    archive_env: ArchiveEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 5, operations. When the database ends the pass's own session (a
    restart, or an administrator terminating every backend), the pass has nothing left
    to unlock: the server released the advisory lock with the session. Sending the
    unlock on the dead connection raised, and the script ended with a traceback. The
    pass now returns what it did, and the next pass takes the lock as usual."""
    env = archive_env
    real = capture_module.run_pass

    def run_then_lose_the_session(*args: Any, **kwargs: Any) -> Any:
        report = real(*args, **kwargs)
        with env.engine.connect() as other:
            (pid,) = other.execute(
                text(
                    "SELECT l.pid FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
                    "WHERE l.locktype = 'advisory' AND l.objid = :key AND l.granted "
                    "AND d.datname = current_database()"
                ),
                {"key": ADVISORY_LOCK_KEY},
            ).scalars()
            assert other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}).scalar()
            other.commit()
        return report

    monkeypatch.setattr(capture_module, "run_pass", run_then_lose_the_session)
    env.provider.current = T0
    report = capture_pass(env.engine, env.provider, env.settings, force=True, reclaim=False)
    assert report.odds is not None and report.odds.status == "ok"
    monkeypatch.undo()
    again = env.capture(T0 + timedelta(seconds=360))
    assert again.locked is False and again.odds is not None and again.odds.status == "ok"


def test_the_capture_script(archive_env: ArchiveEnv) -> None:
    env = archive_env
    enable_archive(env.session_factory, False)
    off = capture_script(env)
    assert off.returncode == 0, off.stderr
    assert "Snapshot archive is off; nothing captured." in off.stdout
    assert total_rows(env) == 0
    # With the flag off the provider is never built: a replay provider pointed at a
    # missing dataset would fail if it were loaded.
    replay = capture_script(
        env,
        extra={"ODDVEX_DATA_PROVIDER": "replay", "ODDVEX_REPLAY_DATA_PATH": "/nonexistent/replay"},
    )
    assert replay.returncode == 0, replay.stderr
    assert "Snapshot archive is off; nothing captured." in replay.stdout

    enable_archive(env.session_factory)
    dry = capture_script(env, "--dry-run")
    assert dry.returncode == 0 and "Dry run, nothing saved" in dry.stdout, dry.stderr
    assert total_rows(env) == 0

    captured = capture_script(env)
    assert captured.returncode == 0, captured.stderr
    assert "odds ok" in captured.stdout and "props ok" in captured.stdout
    again = capture_script(env)
    assert again.returncode == 0 and "odds not due" in again.stdout, again.stdout

    stats = capture_script(env, "--stats")
    assert stats.returncode == 0 and "Snapshot archive on" in stats.stdout, stats.stderr
    # ``--stats`` names what failed: a failed run's error class, and for a failed index
    # rebuild the index and its error's class (nobody has a shell on the preview server,
    # so the worker log and the statistics are all an operator sees).
    with env.session_factory() as db:
        failed = new_run(env.provider, env.settings, "status", T0, status="failed")
        failed.detail = {"error": "ConnectionError"}
        reclaim = new_run(env.provider, env.settings, "reclaim", T0, status="failed")
        reclaim.detail = {"rebuilt": {}, "failed": {"uq_odds_snapshots_key": "QueryCanceled"}}
        db.add_all([failed, reclaim])
        db.commit()
    stats = capture_script(env, "--stats")
    assert "last status: failed (ConnectionError) at" in stats.stdout, stats.stdout
    assert "1 failed (uq_odds_snapshots_key: QueryCanceled)" in stats.stdout, stats.stdout
    with env.session_factory() as db:
        db.execute(delete(SnapshotRun).where(SnapshotRun.status == "failed"))
        db.commit()
    pruned = capture_script(env, "--prune-only", "--force")
    assert pruned.returncode == 0 and "prune ok" in pruned.stdout, pruned.stdout
    # ``--reclaim`` only checks the indexes (PostgreSQL), which are as small as they can
    # be here; on SQLite there is nothing to check. It captures and prunes nothing.
    rows = total_rows(env)
    reclaimed = capture_script(env, "--reclaim")
    assert reclaimed.returncode == 0, reclaimed.stderr
    assert "odds not due; props not due; prune not due" in reclaimed.stdout
    assert "reclaim: nothing to rebuild" in reclaimed.stdout
    assert total_rows(env) == rows


class NoScheduleProvider(ControlledProvider):
    """The schedule itself cannot be read."""

    def list_events(
        self, league: str | None = None, status: str | None = None, on_date: Any = None
    ) -> Any:
        raise TimeoutError("schedule unavailable")


def test_a_schedule_error_is_recorded_as_a_failed_run(archive_env: ArchiveEnv) -> None:
    env = archive_env
    env.provider = NoScheduleProvider()
    report = env.capture(T0)
    assert report.odds is not None and report.odds.status == "failed"
    with env.session_factory() as db:
        (run,) = db.scalars(select(SnapshotRun)).all()
    assert run.detail == {"error": "TimeoutError"}
    assert total_rows(env) == 1


class DoubleheaderProvider(ControlledProvider):
    """One player is offered on two games in scope, PREGAME and OTHER_PREGAME, with the
    first game's offers fixed as they were at T0."""

    def __init__(self) -> None:
        super().__init__()
        event = self.get_event(PREGAME)
        assert event is not None
        self.player_id = self.list_players(team_id=event.home_team_id)[0].id
        self.fixed = super().get_prop_offers(self.player_id)
        self.other_line = 0.0

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        if player_id != self.player_id:
            return super().get_prop_offers(player_id, market)
        offers = [o for o in self.fixed if market is None or o.market == market]
        second = [
            o.model_copy(
                update={
                    "event_id": OTHER_PREGAME,
                    "provider_id": o.provider_id + ":game2",
                    "line": (o.line or 0.0) + 1.0 + self.other_line,
                }
            )
            for o in offers
            if o.event_id == PREGAME
        ]
        return offers + second


def test_a_player_with_two_games_in_scope_keeps_both_games_offers(
    archive_env: ArchiveEnv,
) -> None:
    env = archive_env
    p = DoubleheaderProvider()
    env.provider = p
    env.capture(T0)
    where = (ArchivedProp.player_id == p.player_id,)
    first = count(env, ArchivedProp, *where, ArchivedProp.event_id == PREGAME)
    assert first > 0
    assert count(env, ArchivedProp, *where, ArchivedProp.event_id == OTHER_PREGAME) == first
    # Only the second game's offers change: the first game's rows stay as they were,
    # with no overwrite and no tombstone.
    p.other_line = 0.5
    env.capture(T0 + timedelta(seconds=360))
    assert count(env, ArchivedProp, *where, ArchivedProp.event_id == PREGAME) == first
    assert count(env, ArchivedProp, *where, ArchivedProp.event_id == OTHER_PREGAME) == 2 * first
    second = ArchivedProp.captured_at == T0 + timedelta(seconds=360)
    assert count(env, ArchivedProp, *where, second) == first  # all of them the second game's
    with env.session_factory() as db:
        read = archived_props(db, p, env.settings, p.player_id, None, T0 + timedelta(seconds=400))
    by_game: dict[str, set[Any]] = {}
    for offer in read.offers:
        by_game.setdefault(offer.event_id, set()).add((offer.market, offer.line))
    assert set(by_game) == {PREGAME, OTHER_PREGAME}
    assert len(by_game[PREGAME]) == len(by_game[OTHER_PREGAME])


def test_a_game_leaving_scope_tombstones_its_offers(archive_env: ArchiveEnv) -> None:
    env = archive_env
    p = env.provider
    event = p.get_event(PREGAME)
    assert event is not None
    player_id = p.list_players(team_id=event.home_team_id)[0].id
    env.capture(T0)
    with env.session_factory() as db:
        before = archived_props(db, p, env.settings, player_id, None, T0 + timedelta(seconds=60))
    assert before.offers and {o.status for o in before.offers} >= {"open"}
    stored = count(env, ArchivedProp, ArchivedProp.event_id == PREGAME)
    open_keys = count(
        env, ArchivedProp, ArchivedProp.event_id == PREGAME, ArchivedProp.status != "unavailable"
    )
    # The game goes final and leaves scope: every stored offer of it gets a tombstone,
    # and the props read no longer shows the finished game's offers as open.
    p.finish(PREGAME, 3, 2)
    env.capture(T0 + timedelta(seconds=360))
    tombstones = count(
        env,
        ArchivedProp,
        ArchivedProp.event_id == PREGAME,
        ArchivedProp.status == "unavailable",
        ArchivedProp.captured_at == T0 + timedelta(seconds=360),
    )
    assert tombstones == open_keys
    with env.session_factory() as db:
        after = archived_props(db, p, env.settings, player_id, None, T0 + timedelta(seconds=400))
        # As of before the game left scope, the offers read back as they were.
        earlier = archived_props(db, p, env.settings, player_id, None, T0 + timedelta(seconds=60))
    assert [o for o in after.offers if o.event_id == PREGAME] == []
    assert earlier.offers == before.offers
    # A second pass writes no further tombstones.
    env.capture(T0 + timedelta(seconds=720))
    assert count(env, ArchivedProp, ArchivedProp.event_id == PREGAME) == stored + open_keys


class _Schedule:
    def __init__(self, events: list[Event]) -> None:
        self.events = events

    def list_events(self) -> list[Event]:
        return self.events


def test_a_game_still_upcoming_long_after_its_start_leaves_scope(
    archive_env: ArchiveEnv,
) -> None:
    """A postponed game the provider never updates is captured for at most
    ``UPCOMING_GRACE_HOURS`` after its start time."""
    env = archive_env
    event = env.provider.get_event(PREGAME)
    assert event is not None and event.status == "upcoming"
    now = T0
    inside = event.model_copy(
        update={"id": "delayed", "start_time": now - timedelta(hours=UPCOMING_GRACE_HOURS)}
    )
    outside = event.model_copy(
        update={
            "id": "stuck",
            "start_time": now - timedelta(hours=UPCOMING_GRACE_HOURS, seconds=1),
        }
    )
    found = in_scope(_Schedule([event, inside, outside]), now, env.settings)  # type: ignore[arg-type]
    assert [e.id for e in found] == [PREGAME, "delayed"]


def test_a_game_still_live_long_after_its_start_leaves_scope(archive_env: ArchiveEnv) -> None:
    """A game the provider keeps calling ``live`` would never leave scope, and the prune
    reduces a game only once its last capture has aged out: its rows would stay at full
    resolution and grow until the cap stopped capture for every game. It is captured for
    at most ``LIVE_GRACE_HOURS`` after its start time, and then leaves like any other:
    its prop offers are tombstoned and the prune handles it."""
    env = archive_env
    live = env.provider.get_event(LIVE)
    assert live is not None and live.status == "live"
    now = T0
    inside = live.model_copy(
        update={"id": "long", "start_time": now - timedelta(hours=LIVE_GRACE_HOURS)}
    )
    outside = live.model_copy(
        update={"id": "stuck", "start_time": now - timedelta(hours=LIVE_GRACE_HOURS, seconds=1)}
    )
    found = in_scope(_Schedule([live, inside, outside]), now, env.settings)  # type: ignore[arg-type]
    assert [e.id for e in found] == [LIVE, "long"]


class DelayedGameProvider(ControlledProvider):
    """PREGAME keeps being pushed back: always upcoming, ten hours ahead of the clock, and
    the only game on the schedule. One player is offered on it, with the offers fixed as
    they were at T0."""

    def __init__(self) -> None:
        super().__init__()
        event = super().get_event(PREGAME)
        assert event is not None
        self.event = event
        self.player_id = self.list_players(team_id=event.home_team_id)[0].id
        self.fixed = [o for o in super().get_prop_offers(self.player_id) if o.event_id == PREGAME]

    def _delayed(self) -> Event:
        return self.event.model_copy(
            update={"status": "upcoming", "start_time": self.current + timedelta(hours=10)}
        )

    def list_events(
        self, league: str | None = None, status: str | None = None, on_date: Any = None
    ) -> list[Event]:
        return [self._delayed()]

    def get_event(self, event_id: str) -> Event | None:
        return self._delayed() if event_id == PREGAME else None

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        if player_id != self.player_id:
            return []
        return [o for o in self.fixed if market is None or o.market == market]


def test_an_unchanged_offer_is_stored_again_once_a_day_so_the_props_read_keeps_it(
    archive_env: ArchiveEnv,
) -> None:
    """The props read looks back 48 hours. A game that keeps being pushed back stays in
    scope longer than that with the same offers; each unchanged offer is stored again
    once its latest row is ``PROP_REFRESH_HOURS`` old, so the read still finds it."""
    env = archive_env
    p = DelayedGameProvider()
    env.provider = p
    env.settings = env.settings.model_copy(update={"snapshot_props_interval_seconds": 3600})
    keys = len(p.fixed)
    assert keys > 0
    where = (ArchivedProp.player_id == p.player_id, ArchivedProp.event_id == PREGAME)
    for hour in range(51):
        report = env.capture(T0 + timedelta(hours=hour))
        assert report.props is not None and report.props.status == "ok"
    with env.session_factory() as db:
        written = sorted(db.scalars(select(ArchivedProp.captured_at).where(*where).distinct()))
    assert written == [T0 + timedelta(hours=h) for h in range(0, 51, PROP_REFRESH_HOURS)]
    assert count(env, ArchivedProp, *where) == keys * len(written)
    with env.session_factory() as db:
        read = archived_props(
            db, p, env.settings, p.player_id, None, T0 + timedelta(hours=50, minutes=30)
        )
    assert read.coverage.status == "captured"
    assert len(read.offers) == keys
    assert {o.captured_at for o in read.offers} == {T0 + timedelta(hours=48)}


@pytest.mark.parametrize("props_interval", [360, 3600])
@pytest.mark.parametrize("horizon", [12, 14, 36])
def test_an_offer_unchanged_for_a_day_is_read_at_every_capture_horizon(
    archive_env: ArchiveEnv, horizon: int, props_interval: int
) -> None:
    """Regression (review round 4, blocking). The props read looked back the capture
    horizon plus 12 hours; an unchanged offer is stored again only at the first props
    capture after its row is 24 hours old. With a horizon of 14 hours or less the
    look-back was shorter than that, so between the row's 24th hour and the next props
    capture the read answered ``captured`` without the offer.

    The worst case: the offers are stored at T0, and the next props capture runs one
    second before they are 24 hours old, so it stores nothing. That capture covers reads
    up to the props gap limit after it, when the rows are almost 24 hours and the gap
    limit old. Every offer must still be there, at every allowed horizon; one
    microsecond later the answer is a gap."""
    env = archive_env
    env.settings = env.settings.model_copy(
        update={
            "snapshot_horizon_hours": horizon,
            "snapshot_props_interval_seconds": props_interval,
        }
    )
    p = DelayedGameProvider()  # one game, always ten hours ahead: in scope at every horizon
    env.provider = p
    keys = len(p.fixed)
    second = T0 + timedelta(hours=PROP_REFRESH_HOURS, seconds=-1)
    for moment in (T0, second):
        report = env.capture(moment)
        assert report.props is not None and report.props.status == "ok"
    where = (ArchivedProp.player_id == p.player_id, ArchivedProp.event_id == PREGAME)
    with env.session_factory() as db:
        assert set(db.scalars(select(ArchivedProp.captured_at).where(*where))) == {T0}
    gap = timedelta(seconds=props_max_gap_seconds(env.settings))
    assert gap == timedelta(seconds=2 * props_interval + 120)
    last_covered = second + gap
    assert last_covered - T0 <= prop_lookback(env.settings)
    with env.session_factory() as db:
        at_capture = archived_props(db, p, env.settings, p.player_id, None, second)
        at_the_edge = archived_props(db, p, env.settings, p.player_id, None, last_covered)
        past_it = archived_props(
            db, p, env.settings, p.player_id, None, last_covered + timedelta(microseconds=1)
        )
    for read in (at_capture, at_the_edge):
        assert read.coverage.status == "captured" and read.coverage.captured_at == second
        assert len(read.offers) == keys and {o.captured_at for o in read.offers} == {T0}
    # The gap limit itself is inside: one microsecond more is a gap, with no offers.
    assert past_it.coverage.status == "archive_gap" and past_it.offers == []


def test_the_props_look_back_covers_the_refresh_at_every_allowed_setting() -> None:
    """The look-back is the horizon plus the game, and never less than the refresh age
    plus the props gap limit. The default (36 hours) is the documented 48 hours."""
    assert Settings(_env_file=None).snapshot_prop_lookback_seconds == 48 * 3600
    for horizon in range(1, 169):
        for interval in (60, 360, 3600, 86_400):
            settings = Settings(
                _env_file=None,
                snapshot_horizon_hours=horizon,
                snapshot_props_interval_seconds=interval,
            )
            lookback = settings.snapshot_prop_lookback_seconds
            gap = settings.snapshot_props_max_gap_seconds
            assert gap == 2 * interval + 120
            assert lookback >= PROP_REFRESH_HOURS * 3600 + gap, (horizon, interval)
            assert lookback >= (horizon + 12) * 3600, (horizon, interval)
            assert prop_lookback(settings) == timedelta(seconds=lookback)
    assert Settings(_env_file=None, snapshot_horizon_hours=12).snapshot_prop_lookback_seconds == (
        24 * 3600 + 7320
    )


def test_archive_settings_that_cannot_work_together_are_refused(archive_env: ArchiveEnv) -> None:
    """With a keep period no longer than the props look-back every archived props read
    would answer ``archive_pruned``. Such settings switch the archive off (its flag reads
    as off whatever is stored) and the capture script does nothing; they do not stop the
    application from starting (``test_archive_api.py`` starts one)."""
    assert Settings(_env_file=None).snapshot_settings_problem() is None
    # 48 hours of look-back at the default horizon: two days of keeping is not more.
    short = Settings(_env_file=None, snapshot_keep_days=2, snapshot_retention_days=1)
    problem = short.snapshot_settings_problem()
    assert problem is not None and "ODDVEX_SNAPSHOT_KEEP_DAYS" in problem
    short.validate_for_startup()  # not a reason to refuse to start
    with archive_env.session_factory() as db:
        assert flags.is_enabled(db, "snapshot_archive", archive_env.settings)  # stored: on
        assert not flags.is_enabled(db, "snapshot_archive", short)
        assert flags.flag_states(db, short)["snapshot_archive"] is False
    off = capture_pass(archive_env.engine, archive_env.provider, short, force=True)
    assert off.enabled is False and off.odds is None and off.prune is None
    # Three days is; and so is a shorter keep period under a longer retention.
    assert Settings(_env_file=None, snapshot_keep_days=3).snapshot_settings_problem() is None
    assert Settings(_env_file=None, snapshot_keep_days=1).snapshot_settings_problem() is None
    week = Settings(_env_file=None, snapshot_horizon_hours=168, snapshot_keep_days=7)
    assert week.snapshot_settings_problem() is not None  # 180 hours of look-back
    refused = capture_script(
        archive_env,
        "--force",
        extra={"ODDVEX_SNAPSHOT_KEEP_DAYS": "2", "ODDVEX_SNAPSHOT_RETENTION_DAYS": "1"},
    )
    assert refused.returncode == 2 and "ODDVEX_SNAPSHOT_KEEP_DAYS" in refused.stderr
    assert total_rows(archive_env) == 0


class _PropsDown(ControlledProvider):
    """A feed whose props call fails on every turn (an endpoint down, a plan without
    player props)."""

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        raise ConnectionError("props endpoint down")


def test_a_props_call_that_keeps_failing_leaves_odds_at_their_own_interval(
    archive_env: ArchiveEnv,
) -> None:
    """Review round 6: odds are captured whenever props are due, and a failed props
    capture leaves props due, so while the props call failed odds were captured on every
    120 s turn of the worker (90 odds captures in three hours against 30) and, every
    pass ending at its failed props capture, nothing was pruned. Now props wait for the
    next odds capture that is due anyway: odds every 360 s, props tried with them, and
    the turns between them prune."""
    env = archive_env
    settings = env.settings.model_copy(update={"snapshot_props_interval_seconds": 3600})
    provider = _PropsDown()
    for turn in range(3 * 30):  # the worker loop, every 120 s, for three hours
        provider.current = T0 + timedelta(seconds=120 * turn)
        capture_pass(env.engine, provider, settings)
    with env.session_factory() as db:
        grouped = select(SnapshotRun.kind, SnapshotRun.status, func.count()).group_by(
            SnapshotRun.kind, SnapshotRun.status
        )
        runs = {(kind, status): number for kind, status, number in db.execute(grouped)}
    assert runs == {
        ("odds", "ok"): 30,
        ("props", "failed"): 30,
        ("prune", "started"): 3,
        ("prune", "ok"): 3,
    }


def _script() -> ModuleType:
    """``scripts/capture_snapshots.py`` as a module, to call its ``main`` in-process."""
    spec = importlib.util.spec_from_file_location(
        "capture_snapshots_script", API_ROOT / "scripts" / "capture_snapshots.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_scripts_pass_line_names_what_failed(
    archive_env: ArchiveEnv, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review round 6 (tests): the worker log's line is where the operator reads why a
    pass failed, and nothing pinned it. A failed capture or prune names the class of its
    error, a failed rebuild each index and the class of its error; the exit status is 1."""
    script = _script()

    def run(kind: str, status: str, **detail: Any) -> RunSummary:
        return RunSummary(
            run_id=1,
            kind=kind,
            status=status,
            captured_at=T0,
            events_in_scope=0,
            rows_written=12 if status == "ok" else 0,
            rows_unchanged=3 if status == "ok" else 0,
            rows_deleted=0,
            detail=detail or None,
        )

    reports = [
        PassReport(
            enabled=True,
            odds=run("odds", "ok"),
            props=run("props", "failed", error="ConnectionError"),
            reclaim=run(
                "reclaim",
                "failed",
                rebuilt={"ix_odds_snapshots_captured_at": [3, 2, 1]},
                dropped={},
                failed={"uq_odds_snapshots_key": "QueryCanceled", "connection": "AdminShutdown"},
                freed_bytes=2048,
            ),
        ),
        PassReport(enabled=True, prune=run("prune", "failed", error="OperationalError")),
    ]
    monkeypatch.setattr(script, "get_settings", lambda: archive_env.settings)
    monkeypatch.setattr(script, "capture_pass", lambda *args, **kwargs: reports.pop(0))
    assert script.main([]) == 1
    assert capsys.readouterr().out.strip() == (
        "Snapshot archive: odds ok, 12 row(s) written, 3 unchanged; props failed "
        "(ConnectionError), 0 row(s) written, 0 unchanged; prune not due; reclaim failed, "
        "1 index(es) rebuilt, 2 failed (connection: AdminShutdown, uq_odds_snapshots_key: "
        "QueryCanceled), 2,048 bytes freed."
    )
    assert script.main([]) == 1
    assert capsys.readouterr().out.strip() == (
        "Snapshot archive: odds not due; props not due; prune failed (OperationalError), "
        "0 row(s) deleted."
    )
