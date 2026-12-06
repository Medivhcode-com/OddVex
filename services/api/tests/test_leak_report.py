"""F03 Leak Report: the "Done when" tests and the report's bounds.

Everything is synthetic (``leak_support``): every expected figure below is worked by hand
from the fixture quotes (``LEAK_QUOTES`` there; the arithmetic is in the comments).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from oddvex_api.archive import closing as closing_module
from oddvex_api.archive import placement as placement_module
from oddvex_api.archive.capture import new_run
from oddvex_api.db import ArchivedEvent, ArchivedOdds, SnapshotRun
from oddvex_api.flags import service as flags
from oddvex_api.provenance import codecs
from oddvex_api.provenance.replay import extract, reproduce

from .archive_support import ARCHIVE_SETTINGS, PREGAME
from .conftest import AppFactory, auth_headers
from .fakes import ControlledProvider
from .leak_support import (
    REPORT_NOW,
    KeyedProvider,
    add_leak_bets,
    capture_leak_world,
    user_id_of,
)
from .suppression_support import end_quiet, make_quiet

ADA = "ada@example.test"
W11 = {"week": "2026-W11"}
W10 = {"week": "2026-W10"}


@dataclass
class LeakWorld:
    client: TestClient
    app: FastAPI
    provider: ControlledProvider
    headers: dict[str, str]
    user_id: str
    bets: dict[str, str]

    def get(self, path: str, **params: str) -> Any:
        response = self.client.get(path, params=params, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()


def set_flags(app: FastAPI, **values: bool) -> None:
    with app.state.session_factory() as db:
        for key, enabled in values.items():
            flags.set_flag(db, key, enabled)
        db.commit()


@contextmanager
def leak_world_on(
    make_app: AppFactory, provider: ControlledProvider, **settings: Any
) -> Iterator[LeakWorld]:
    app = make_app(provider=provider, **{**ARCHIVE_SETTINGS, **settings})
    with TestClient(app) as client:
        set_flags(app, snapshot_archive=True, leak_report=True, calculation_provenance=True)
        capture_leak_world(app, provider)
        provider.current = REPORT_NOW
        headers = auth_headers(client, ADA)
        with app.state.session_factory() as db:
            user_id = user_id_of(db, ADA)
            bets = add_leak_bets(db, user_id)
            db.commit()
        yield LeakWorld(client, app, provider, headers, user_id, bets)


@pytest.fixture(params=["controlled", "keyed"])
def leak_world(request: pytest.FixtureRequest, make_app: AppFactory) -> Iterator[LeakWorld]:
    provider = ControlledProvider() if request.param == "controlled" else KeyedProvider()
    with leak_world_on(make_app, provider) as world:
        yield world


@pytest.fixture
def controlled_world(make_app: AppFactory) -> Iterator[LeakWorld]:
    with leak_world_on(make_app, ControlledProvider()) as world:
        yield world


# ----------------------------------------------------------- hand-worked literals
#: The fixture account's week 2026-W11 (B1 to B11), worked by hand:
#: cost: priced B1 $0.91 (50 x (1 - 1.8 / 1.833333), northline -120); B2 $0.00 (2.6,
#: above summit's +150 = 2.5: 20 x (1 - 2.6 / 2.5) = -0.80, floored at 0); B4 $0.16
#: (10 x (1 - 1.740741 / 1.769231), summit -130 at 20:55); B10 $0.27 (20 x (1 - 1.666667 /
#: 1.689655), summit -145); B11 $0.15 (10 x (1 - 1.714286 / 1.740741), summit -135): 1.49
#: over 110 staked, share 0.013545.
#: CLV against the best close at your books (20:55): B1 1.8 / 1.769231 - 1 = 0.017391,
#: B2 2.6 / 2.4 - 1 = 0.083333, B6 1.909091 / 1.769231 - 1 = 0.079051; mean 0.059925.
#: Results: settled B1 +40, B2 -20, B3 -10, B5 -10, B7 +9.09, B8 -10, B9 void, B10 +13.33:
#: 12.42 on 130 staked, ROI 0.095538.
HEADLINE_W11: dict[str, Any] = {
    "week": "2026-W11",
    "starts_at": "2026-03-09T00:00:00Z",
    "ends_at": "2026-03-16T00:00:00Z",
    "complete": False,
    "as_of": "2026-03-14T21:10:00Z",
    "previous_week": "2026-W10",
    "next_week": None,
    "suppressed": False,
    "note": None,
    "data_mode": "synthetic",
    "books": ["northline", "summit"],
    "books_source": "bets",
    "bets_count": 11,
    "max_bets": 200,
    "min_interval_sample": 10,
    "max_gap_seconds": 840,
    "placement_pruning_possible": False,
    "cost": {
        "status": "ok",
        "priced": 5,
        "not_priced": 6,
        "at_or_better": 1,
        "overpaid": 1.49,
        "staked": 110.0,
        "share": 0.013545,
        "share_low": None,
        "share_high": None,
        "interval_reason": "too_few_bets",
        "reasons": [
            {"reason": "archive_gap", "count": 1},
            {"reason": "leg_not_structured", "count": 1},
            {"reason": "none_at_your_books", "count": 1},
            {"reason": "not_a_single", "count": 1},
            {"reason": "stale_at_placement", "count": 1},
            {"reason": "void", "count": 1},
        ],
    },
    "results": {
        "settled": 8,
        "pending": 3,
        "without_amount": 0,
        "sample": 7,
        "staked": 130.0,
        "profit": 12.42,
        "roi": 0.095538,
        "roi_low": None,
        "roi_high": None,
        "interval_reason": "too_few_bets",
    },
    "clv": {
        "status": "ok",
        "sample": 3,
        "beat_close": 3,
        "average": 0.059925,
        "low": None,
        "high": None,
        "interval_reason": "too_few_bets",
        "pending_close": 1,
        "not_priced": 7,
        "reasons": [
            {"reason": "close_not_captured", "count": 2},
            {"reason": "leg_not_structured", "count": 1},
            {"reason": "none_at_your_books", "count": 1},
            {"reason": "not_a_single", "count": 1},
            {"reason": "placed_after_close", "count": 1},
            {"reason": "void", "count": 1},
        ],
    },
}

#: Per bet: (cost reason, overpaid, best at your books (book, american), best overall
#: (book, american), CLV reason, CLV, close (book, american)).
BETS_W11: dict[str, tuple[Any, ...]] = {
    "B1": (None, 0.91, ("northline", -120), ("cardinal", -110), None, 0.017391, ("summit", -130)),
    "B2": (None, 0.0, ("summit", 150), ("summit", 150), None, 0.083333, ("summit", 140)),
    "B3": ("none_at_your_books", None, None, ("cardinal", -120), "none_at_your_books", None, None),
    "B4": (None, 0.16, ("summit", -130), ("cardinal", -125), "placed_after_close", None, None),
    "B5": ("not_a_single", None, None, None, "not_a_single", None, None),
    "B6": ("archive_gap", None, None, None, None, 0.079051, ("summit", -130)),
    "B7": ("stale_at_placement", None, None, None, "close_not_captured", None, None),
    "B8": ("leg_not_structured", None, None, None, "leg_not_structured", None, None),
    "B9": ("void", None, None, None, "void", None, None),
    "B10": (None, 0.27, ("summit", -145), ("summit", -145), "close_not_captured", None, None),
    "B11": (None, 0.15, ("summit", -135), ("summit", -135), "not_closed", None, None),
}

BY_TYPE_W11 = [
    {
        "key": "straight",
        "bets": 10,
        "settled": 7,
        "sample": 6,
        "staked": 120.0,
        "profit": 22.42,
        "roi": 0.186833,
        "roi_low": None,
        "roi_high": None,
        "interval_reason": "too_few_bets",
    },
    {
        "key": "parlay",
        "bets": 1,
        "settled": 1,
        "sample": 1,
        "staked": 10.0,
        "profit": -10.0,
        "roi": -1.0,
        "roi_low": None,
        "roi_high": None,
        "interval_reason": "too_few_bets",
    },
]

PAUSED_FIELDS: dict[str, Any] = {
    "week": "2026-W11",
    "starts_at": "2026-03-09T00:00:00Z",
    "ends_at": "2026-03-16T00:00:00Z",
    "complete": False,
    "as_of": "2026-03-14T21:10:00Z",
    "previous_week": "2026-W10",
    "next_week": None,
    "suppressed": True,
    "note": (
        "The Leak Report is paused while Quiet Mode is on. Your bets, records and settings "
        "are still here."
    ),
    "data_mode": "synthetic",
    "books": None,
    "books_source": None,
    "bets_count": None,
    "max_bets": None,
    "min_interval_sample": None,
    "max_gap_seconds": None,
}
PAUSED_HEADLINE = {
    **PAUSED_FIELDS,
    "placement_pruning_possible": None,
    "cost": None,
    "results": None,
    "clv": None,
}
PAUSED_BREAKDOWN = {**PAUSED_FIELDS, "bets_status": None, "by_bet_type": None, "bets": None}


def _without_provenance(body: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in body.items() if key != "provenance"}


def _quote(row: dict[str, Any] | None) -> tuple[str, int] | None:
    return None if row is None else (row["sportsbook"]["key"], row["price"]["american"])


def _check_breakdown_w11(body: dict[str, Any], bets: dict[str, str]) -> None:
    names = {bet_id: name for name, bet_id in bets.items()}
    assert body["bets_status"] == "ok"
    assert body["by_bet_type"] == BY_TYPE_W11
    seen = {}
    for row in body["bets"]:
        name = names[row["bet_id"]]
        seen[name] = (
            row["cost_reason"],
            row["overpaid"],
            _quote(row["best"]),
            _quote(row["best_overall"]),
            row["clv_reason"],
            row["clv"],
            _quote(row["close"]),
        )
    assert seen == BETS_W11
    # In placement order, then by id (B1, B5, B9, B10 and B11 share 19:31:40; B2 and B3
    # share 19:36:40).
    order = [(row["placed_at"], row["bet_id"]) for row in body["bets"]]
    assert order == sorted(order)
    shown = [names[bet_id] for _, bet_id in order]
    assert set(shown[:5]) == {"B1", "B5", "B9", "B10", "B11"} and set(shown[7:9]) == {"B2", "B3"}
    assert shown[5:7] == ["B8", "B7"] and shown[9:] == ["B6", "B4"]


def _assert_replays(body: dict[str, Any]) -> None:
    """The ``provenance`` alone, after a JSON round trip, gives every bound value."""
    provenance = json.loads(json.dumps(body["provenance"]))
    values = reproduce(provenance)
    assert values, "no field recorded"
    for path, value in values.items():
        assert json.loads(json.dumps(value)) == extract(body, path), path


def _latest_odds_rows(db: Session, event_id: str, market: str, moment: Any) -> list[list[Any]]:
    """The test's own selection of a leg's quotes at a capture: the latest row per book
    at or before the capture's time."""
    rows = db.scalars(
        select(ArchivedOdds)
        .where(
            ArchivedOdds.event_id == event_id,
            ArchivedOdds.market == market,
            ArchivedOdds.captured_at <= moment,
        )
        .order_by(ArchivedOdds.captured_at)
    ).all()
    latest: dict[str, ArchivedOdds] = {}
    for row in rows:
        latest[row.sportsbook_id] = row
    return sorted(
        # A stored outcome is [key, name, line, price]; a quote names no outcome text.
        [
            r.sportsbook_id,
            r.status,
            codecs.iso(r.last_updated),
            [[key, line, price] for key, _, line, price in r.outcomes],
        ]
        for r in latest.values()
    )


def _covering_capture(db: Session, placed_at: Any) -> Any:
    """The latest ``ok`` odds capture at or before ``placed_at``, within 840 s."""
    run = db.scalar(
        select(SnapshotRun)
        .where(
            SnapshotRun.kind == "odds",
            SnapshotRun.status == "ok",
            SnapshotRun.captured_at <= placed_at,
        )
        .order_by(SnapshotRun.captured_at.desc())
        .limit(1)
    )
    assert run is not None and (placed_at - run.captured_at).total_seconds() <= 840
    return run.captured_at


def _last_pregame_capture(db: Session, event_id: str) -> Any:
    return db.scalar(
        select(ArchivedEvent.captured_at)
        .where(ArchivedEvent.event_id == event_id, ArchivedEvent.status == "upcoming")
        .order_by(ArchivedEvent.captured_at.desc())
        .limit(1)
    )


def _start_prune(app: FastAPI, provider: ControlledProvider) -> None:
    """A prune start: the marker every archive read compares (P0.1)."""
    with app.state.session_factory() as db:
        db.add(new_run(provider, app.state.settings, "prune", provider.now(), status="started"))
        db.commit()


# ---------------------------------------------------------------- "Done when" 1
def test_every_figure_reproduces_from_snapshots_for_the_fixture_account(
    leak_world: LeakWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = leak_world
    prov = {"provenance": "true"}

    # (1) Every figure equals its hand-worked literal.
    headline = world.get("/v1/leak-report", **W11, **prov)
    assert _without_provenance(headline) == HEADLINE_W11
    breakdown = world.get("/v1/leak-report/breakdown", **W11, **prov)
    _check_breakdown_w11(breakdown, world.bets)
    w10 = world.get("/v1/leak-report/breakdown", **W10, **prov)
    # premium_gating is off: every account is in preview, with 52 weeks.
    assert w10["next_week"] == "2026-W11" and w10["previous_week"] == "2026-W09"
    [b12] = w10["bets"]
    assert b12["bet_id"] == world.bets["B12"]
    assert (b12["cost_reason"], b12["clv_reason"]) == ("not_captured", "not_captured")
    assert b12["overpaid"] is None and b12["clv"] is None
    w10_headline = world.get("/v1/leak-report", **W10, **prov)
    assert w10_headline["cost"]["reasons"] == [{"reason": "not_captured", "count": 1}]
    assert w10_headline["results"]["profit"] == 9.09

    # (2) Each provenance alone replays every bound number and label.
    for body in (headline, breakdown, w10, w10_headline):
        _assert_replays(body)

    # (3) The recorded inputs are the archive rows, selected here by the test's own query.
    inputs = {bet["id"]: bet for bet in headline["provenance"]["inputs"]["bets"]}
    rows = {row["bet_id"]: row for row in breakdown["bets"]}
    with world.app.state.session_factory() as db:
        for name in ("B1", "B2", "B4", "B10", "B11"):
            bet_id = world.bets[name]
            given = inputs[bet_id]
            placed_at = rows[bet_id]["placed_at"]
            placed = _parse(placed_at)
            capture = _covering_capture(db, placed)
            leg = given["leg"]
            event_id = _event_of(world, name)
            assert sorted(given["placement"]["quotes"]) == _latest_odds_rows(
                db, event_id, leg["market"], capture
            ), name
            assert given["placement"]["clock"]["now"] == placed_at
            # The placement-prices route gives the same best price, and replays too.
            prices = world.get(f"/v1/bets/{bet_id}/placement-prices", **prov)
            assert _quote(prices["legs"][0]["best_at_your_books"]) == _quote(rows[bet_id]["best"])
            _assert_replays(prices)
        for name in ("B1", "B2", "B6"):
            given = inputs[world.bets[name]]
            close = _last_pregame_capture(db, _event_of(world, name))
            assert given["close"]["clock"]["now"] == codecs.iso(close)
            assert sorted(given["close"]["quotes"]) == _latest_odds_rows(
                db, _event_of(world, name), given["leg"]["market"], close
            )

    # (4) The answers without provenance are the answers with it, minus the member.
    assert world.get("/v1/leak-report", **W11) == _without_provenance(headline)
    assert world.get("/v1/leak-report/breakdown", **W11) == _without_provenance(breakdown)

    # (5) A prune that starts during a read makes that read run again (the extra calls are
    # counted against a build without a prune), and the answer is the same.
    calls = {"close": 0, "placement": 0}
    prune_at: dict[str, Any] = {"close": None, "placement": None}
    real_closing, real_best = closing_module.closing_moment, placement_module.placement_best

    def closing_counted(*args: Any, **kwargs: Any) -> Any:
        found = real_closing(*args, **kwargs)
        calls["close"] += 1
        if args[2] == prune_at["close"]:
            prune_at["close"] = None
            _start_prune(world.app, world.provider)
        return found

    def best_counted(*args: Any, **kwargs: Any) -> Any:
        calls["placement"] += 1
        if calls["placement"] == prune_at["placement"]:
            _start_prune(world.app, world.provider)
        return real_best(*args, **kwargs)

    monkeypatch.setattr(closing_module, "closing_moment", closing_counted)
    monkeypatch.setattr(placement_module, "placement_best", best_counted)
    assert world.get("/v1/leak-report/breakdown", **W11) == _without_provenance(breakdown)
    plain = dict(calls)
    # The prune starts inside the first bet's placement read (its only placement_best
    # call) and inside the NHL game's closing read (after closing_moment, before its
    # legs are read at the close).
    calls.update(close=0, placement=0)
    prune_at.update(close=PREGAME, placement=1)
    again = world.get("/v1/leak-report/breakdown", **W11)
    assert again == _without_provenance(breakdown)
    # One more closing_moment (the NHL game read again); one more placement_best for the
    # first bet's placement read, plus one per leg read again at the NHL close: the five
    # single bets on it that are read (B1, B2, B3, B4, B6; B9 is void).
    assert calls["close"] == plain["close"] + 1, (calls, plain)
    assert calls["placement"] == plain["placement"] + 1 + 5, (calls, plain)


def _parse(text: str) -> Any:
    from datetime import datetime

    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _event_of(world: LeakWorld, name: str) -> str:
    from .leak_support import LEAK_BETS

    [spec] = [b for b in LEAK_BETS if b.name == name]
    return str(spec.legs[0]["event_id"])


# ---------------------------------------------------------------- "Done when" 2
@contextmanager
def statements(app: FastAPI) -> Iterator[list[str]]:
    seen: list[str] = []

    def listen(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(statement)

    event.listen(app.state.engine, "before_cursor_execute", listen)
    try:
        yield seen
    finally:
        event.remove(app.state.engine, "before_cursor_execute", listen)


#: The user's bets and every archive table (P0.1's ``event_snapshots``, ``odds_snapshots``
#: and ``snapshot_runs``): a paused answer reads none of them.
_PRIVATE_TABLES = ("bets", "bet_legs", "event_snapshots", "odds_snapshots", "snapshot_runs")


@pytest.mark.parametrize("mode", ["quiet_user", "quiet_plan"])
def test_the_report_is_suppressed_during_quiet_mode(controlled_world: LeakWorld, mode: str) -> None:
    world = controlled_world
    set_flags(world.app, suppression_hook=True, profile_settings=True)
    make_quiet(world.app, world.user_id, mode, REPORT_NOW - timedelta(minutes=5))
    source = "user" if mode == "quiet_user" else "plan"
    for path, paused in (
        ("/v1/leak-report", PAUSED_HEADLINE),
        ("/v1/leak-report/breakdown", PAUSED_BREAKDOWN),
    ):
        with statements(world.app) as seen:
            response = world.client.get(path, params=W11, headers=world.headers)
        assert response.status_code == 200, response.text
        assert response.headers.get("X-OddVex-Suppressed") == source
        assert response.json() == paused
        touched = [s for s in seen if any(f" {t}" in s for t in _PRIVATE_TABLES)]
        assert touched == [], touched
        profile_reads = [s for s in seen if "profile_settings" in s]
        assert len(profile_reads) <= 1, profile_reads  # the hook's own read

    # Control: the quiet ended, the same requests give figures and no header.
    end_quiet(world.app, world.user_id, REPORT_NOW - timedelta(minutes=1))
    response = world.client.get("/v1/leak-report", params=W11, headers=world.headers)
    assert "X-OddVex-Suppressed" not in response.headers
    assert response.json() == HEADLINE_W11

    # Control: quiet again with the hook flag off: figures are returned.
    make_quiet(world.app, world.user_id, mode, REPORT_NOW - timedelta(seconds=30))
    set_flags(world.app, suppression_hook=False)
    response = world.client.get("/v1/leak-report/breakdown", params=W11, headers=world.headers)
    assert "X-OddVex-Suppressed" not in response.headers
    _check_breakdown_w11(response.json(), world.bets)
