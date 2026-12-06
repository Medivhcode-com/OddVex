"""F03 additions to the P0.1 archive: when a game closed (``archive.closing``), its retry
on a prune, the placement-prices carrier against P0.1's read, ``placement_best`` against
``Board.best_price``, and the one-reader rule for ``leak/``.

Synthetic only. Event rows and runs are written by hand where the closing table needs a
shape the capture pass would not produce (a game first seen in play, a game captured
``upcoming`` after its start).
"""

from __future__ import annotations

import ast
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from oddvex_api.archive import closing as closing_module
from oddvex_api.archive.capture import new_run
from oddvex_api.archive.closing import Closing, close_reads, closing_moment
from oddvex_api.archive.placement import placement_prices
from oddvex_api.archive.prune import prune_archive
from oddvex_api.archive.view import READ_ATTEMPTS, ArchiveBusy
from oddvex_api.board import Board
from oddvex_api.cache import InMemoryTTLCache
from oddvex_api.db import ArchivedEvent, Bet, SnapshotRun
from oddvex_api.provenance import codecs
from oddvex_api.quant.placement import placement_best

from .archive_support import ArchiveEnv, archive_env
from .conftest import AppFactory
from .fakes import ControlledProvider
from .leak_support import LEAK_BETS, REPORT_NOW
from .test_leak_report import leak_world_on, set_flags

__all__ = ["archive_env"]

START = datetime.fromisoformat("2026-03-14T21:00:00+00:00")
EVENT = "evt_closing_fixture"


def _run(env: ArchiveEnv, db: Session, at: datetime, kind: str = "odds") -> SnapshotRun:
    run = new_run(env.provider, env.settings, kind, at)  # type: ignore[arg-type]
    db.add(run)
    db.flush()
    return run


def _row(env: ArchiveEnv, db: Session, at: datetime, status: str, start: datetime = START) -> None:
    run = _run(env, db, at)
    db.add(
        ArchivedEvent(
            run_id=run.id,
            captured_at=at,
            provider=env.provider.name,
            provider_id=EVENT,
            fetched_at=at,
            event_id=EVENT,
            league="nhl",
            home_team_id="home",
            away_team_id="away",
            status=status,
            start_time=start,
            markets=["moneyline"],
        )
    )
    db.flush()


def _m(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


#: (case, rows as (minutes from the start, status), later odds run (minutes) or None,
#: expected).
CLOSING_TABLE: list[tuple[str, list[tuple[float, str]], float | None, Closing]] = [
    ("no row", [], None, Closing("not_captured")),
    ("upcoming, no capture past the start", [(-5, "upcoming")], None, Closing("not_closed")),
    # The game was not in the capture after its start and was never seen in play: it may
    # have been postponed or cancelled, so no close is claimed (review round 1).
    (
        "upcoming, a capture ran past the start without it",
        [(-5, "upcoming")],
        6,
        Closing("start_not_seen"),
    ),
    (
        "upcoming, then seen in play",
        [(-5, "upcoming"), (1, "live")],
        None,
        Closing("closed", _m(-5)),
    ),
    (
        "left the feed long before the start",
        [(-20, "upcoming")],
        6,
        Closing("start_not_seen"),
    ),
    # The status lagged past the start (review round 2): a capture 5 minutes before the
    # start exists, but which capture was the last before the game started cannot be
    # confirmed, so the reason does not say that no capture was taken.
    (
        "still captured upcoming after the start",
        [(-5, "upcoming"), (3, "upcoming")],
        6,
        Closing("start_time_passed_upcoming"),
    ),
    (
        "captured upcoming before and after the start, then live",
        [(-5, "upcoming"), (3, "upcoming"), (5, "live")],
        None,
        Closing("start_time_passed_upcoming"),
    ),
    ("first seen in play", [(2, "live")], None, Closing("close_not_captured")),
    (
        "captured upcoming after its start",
        [(1, "upcoming"), (4, "live")],
        None,
        Closing("start_time_passed_upcoming"),
    ),
    (
        "last pregame 14 minutes out",
        [(-14, "upcoming"), (2, "live")],
        None,
        Closing("closed", _m(-14)),
    ),
    (
        "last pregame 15 minutes out",
        [(-15, "upcoming"), (2, "live")],
        None,
        Closing("close_not_captured"),
    ),
    (
        "final after a close",
        [(-6, "upcoming"), (1, "live"), (180, "final")],
        None,
        Closing("closed", _m(-6)),
    ),
]


@pytest.mark.parametrize(
    ("rows", "later", "expected"),
    [case[1:] for case in CLOSING_TABLE],
    ids=[case[0] for case in CLOSING_TABLE],
)
def test_closing_moment_table(
    archive_env: ArchiveEnv, rows: list[tuple[float, str]], later: float | None, expected: Closing
) -> None:
    env = archive_env
    with env.session_factory() as db:
        for minutes, status in rows:
            _row(env, db, _m(minutes), status)
        if later is not None:
            _run(env, db, _m(later))
        db.commit()
        assert closing_moment(db, env.provider.name, EVENT, env.settings) == expected


def test_a_prune_during_the_close_read_retries_then_gives_up(
    archive_env: ArchiveEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each attempt reads the prune marker before and after; a prune started between
    them makes the read run again, and :data:`READ_ATTEMPTS` of them in a row give
    :class:`ArchiveBusy` (attempts counted)."""
    env = archive_env
    with env.session_factory() as db:
        _row(env, db, _m(-5), "upcoming")
        _row(env, db, _m(1), "live")
        db.commit()
        attempts = {"n": 0, "prunes": 0}
        real = closing_module.closing_moment

        def with_prune(*args: Any, **kwargs: Any) -> Closing:
            attempts["n"] += 1
            found = real(*args, **kwargs)
            if attempts["prunes"] < attempts["limit"]:
                attempts["prunes"] += 1
                db.add(new_run(env.provider, env.settings, "prune", _m(7), status="started"))
                db.flush()
            return found

        monkeypatch.setattr(closing_module, "closing_moment", with_prune)
        attempts["limit"] = 1
        found = close_reads(db, env.provider, env.settings, {EVENT: []}, [], [])
        assert found[EVENT].closing == Closing("closed", _m(-5))
        assert attempts["n"] == 2

        attempts.update(n=0, prunes=0, limit=READ_ATTEMPTS)
        with pytest.raises(ArchiveBusy):
            close_reads(db, env.provider, env.settings, {EVENT: []}, [], [])
        assert attempts["n"] == READ_ATTEMPTS


# ------------------------------------------------------ the fixture world (F03)
def test_closings_are_the_same_after_the_prune(make_app: AppFactory) -> None:
    with leak_world_on(make_app, ControlledProvider()) as world:
        events = sorted({str(b.legs[0]["event_id"]) for b in LEAK_BETS if b.legs[0]["event_id"]})
        settings = world.app.state.settings

        def closings() -> dict[str, Closing]:
            with world.app.state.session_factory() as db:
                return {e: closing_moment(db, world.provider.name, e, settings) for e in events}

        before = closings()
        assert {c.status for c in before.values()} >= {"closed", "close_not_captured"}
        world.provider.current = REPORT_NOW + timedelta(days=8)
        summary = prune_archive(world.app.state.engine, world.provider, settings, force=True)
        assert summary is not None and summary.status == "ok" and summary.rows_deleted > 0
        assert closings() == before


def test_placement_prices_route_equals_the_p01_read(make_app: AppFactory) -> None:
    """The placement-prices route (now a P0.2 carrier through ``archive.placement_prices``)
    answers each leg exactly as P0.1's read does, for every fixture bet."""
    with leak_world_on(make_app, ControlledProvider()) as world:
        set_flags(world.app, calculation_provenance=False)
        client: TestClient = world.client
        with world.app.state.session_factory() as db:
            for name, bet_id in world.bets.items():
                bet = db.get(Bet, bet_id)
                assert bet is not None
                body = client.get(f"/v1/bets/{bet_id}/placement-prices", headers=world.headers)
                assert body.status_code == 200, body.text
                books = body.json()["books"]
                expected = placement_prices(
                    db, world.provider, world.app.state.settings, bet, books
                )
                legs = body.json()["legs"]
                assert legs == [leg.model_dump(mode="json") for leg in expected], name


def test_placement_best_equals_board_best_price(make_app: AppFactory) -> None:
    """``placement_best`` and ``Board.best_price`` pick the same price, book and line for
    every outcome of every market of the fixture's games, overall and at the user's books."""
    with leak_world_on(make_app, ControlledProvider()) as world:
        provider = world.provider
        board = Board(provider, world.app.state.settings, InMemoryTTLCache())
        sportsbooks = [[b.id, b.key] for b in provider.list_sportsbooks()]
        mine = [b.id for b in provider.list_sportsbooks() if b.key in ("northline", "summit")]
        compared = 0
        for event in provider.list_events():
            for market in ("moneyline", "spread", "total"):
                quotes = codecs.quotes(provider.get_odds(event.id, market))
                outcomes = {(o[0], o[1]) for q in quotes for o in q[3]}
                for outcome_key, line in outcomes:
                    the_line = None if market == "moneyline" else line
                    for books in (None, mine):
                        clock = board.clock(event)
                        found = placement_best(
                            quotes, clock, books or [], sportsbooks, market, outcome_key, the_line
                        )
                        best = board.best_price(event, market, outcome_key, the_line, books)
                        mine_or_all = found["best"] if books else found["best_overall"]
                        if best is None:
                            assert mine_or_all is None
                        else:
                            assert mine_or_all is not None
                            assert (
                                mine_or_all["price"],
                                mine_or_all["book_key"],
                                mine_or_all["line"],
                            ) == (best.price, best.sportsbook.key, best.line)
                        compared += 1
        assert compared >= 20


def test_leak_reads_no_archive_table_itself() -> None:
    """Every price in the report comes through ``archive.placement`` and
    ``archive.closing``: no module of ``leak/`` names an archive model or table."""
    root = Path(__file__).resolve().parents[1] / "src" / "oddvex_api" / "leak"
    forbidden = {"ArchivedEvent", "ArchivedOdds", "SnapshotRun", "ArchiveView"}
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        assert not names & forbidden, (path.name, names & forbidden)
        text = path.read_text(encoding="utf-8")
        assert "odds_snapshots" not in text and "event_snapshots" not in text, path.name
