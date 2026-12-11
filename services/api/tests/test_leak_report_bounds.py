"""F03 Leak Report: tiers, flags, weeks, the bet cap, the statement and memory bounds, the
build slots and rate, the retention prune, and F02's inbox corrections.

Synthetic only: the world of ``leak_support`` (see ``test_leak_report.py``).
"""

from __future__ import annotations

import inspect
import time
import tracemalloc
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from oddvex_api.archive.prune import prune_archive
from oddvex_api.db import User
from oddvex_api.entitlements.catalog import CATALOG
from oddvex_api.leak import limits, weeks
from oddvex_api.leak import router as leak_router
from oddvex_api.ratelimit import SlidingWindowRateLimiter

from .archive_support import ARCHIVE_SETTINGS, OTHER_PREGAME, PREGAME, PREGAME_2
from .conftest import AppFactory, SettingsFactory, auth_headers
from .fakes import ControlledProvider
from .leak_support import REPORT_NOW, LeakBet, add_leak_bets, capture_at, user_id_of
from .sync_inbox_support import scenario_world
from .test_leak_report import (
    HEADLINE_W11,
    W10,
    W11,
    LeakWorld,
    leak_world_on,
    set_flags,
    statements,
)

ADA = "ada@example.test"
GRACE = "grace@example.test"
ARCHIVE_TABLES = ("odds_snapshots", "event_snapshots", "snapshot_runs")
PLACED_READ = {"not_a_single", "void", "leg_not_structured"}


@pytest.fixture
def world(make_app: AppFactory) -> Iterator[LeakWorld]:
    with leak_world_on(make_app, ControlledProvider()) as found:
        yield found


def _set_plan(world: LeakWorld, plan: str) -> None:
    with world.app.state.session_factory() as db:
        db.execute(update(User).where(User.id == world.user_id).values(plan=plan))
        db.commit()


def _error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json()["error"]
    assert body["code"] == code, body
    return body


def _touches(seen: list[str], tables: tuple[str, ...]) -> list[str]:
    return [s for s in seen if any(f" {t}" in s for t in tables)]


def _straight(name: str, seconds: int, event_id: str, **extra: Any) -> LeakBet:
    return LeakBet(
        name,
        seconds,
        "straight",
        [{"event_id": event_id, "market": "moneyline", "outcome_key": "home"}],
        extra.get("stake", "10.00"),
        extra.get("price", "1.909091"),
        extra.get("status", "settled"),
        extra.get("result", "won"),
        extra.get("profit", "1.00"),
    )


# ------------------------------------------------------------------- tiers (OQ-60)
def test_headline_provenance_is_not_gated_and_holds_per_bet_inputs(world: LeakWorld) -> None:
    """The tier split F03 ships (OQ-60): with ``premium_gating`` on, a free account gets the
    headline of this week and last week, provenance included, and that provenance holds
    each priced bet's placement and close quotes; the breakdown is premium, and two weeks
    back is refused before any bet is read."""
    set_flags(world.app, premium_gating=True)
    body = world.get("/v1/leak-report", **W11, provenance="true")
    by_id = {bet["id"]: bet for bet in body["provenance"]["inputs"]["bets"]}
    for name in ("B1", "B2", "B4", "B10", "B11"):
        assert by_id[world.bets[name]]["placement"]["quotes"], name
    for name in ("B1", "B2", "B6"):
        assert by_id[world.bets[name]]["close"]["quotes"], name

    breakdown = world.client.get("/v1/leak-report/breakdown", params=W11, headers=world.headers)
    assert _error(breakdown, 403, "plan_required")["details"]["required_plan"] == "premium"

    w10 = world.get("/v1/leak-report", **W10)
    assert w10["previous_week"] is None and w10["next_week"] == "2026-W11"
    with statements(world.app) as seen:
        w09 = world.client.get(
            "/v1/leak-report", params={"week": "2026-W09"}, headers=world.headers
        )
    assert _error(w09, 403, "allowance_reached")["details"]["required_plan"] == "premium"
    assert _touches(seen, ("bets", "bet_legs", *ARCHIVE_TABLES)) == []


def test_premium_gets_the_breakdown_and_52_weeks(world: LeakWorld) -> None:
    set_flags(world.app, premium_gating=True)
    _set_plan(world, "premium")
    assert world.get("/v1/leak-report/breakdown", **W11)["bets_status"] == "ok"
    monday = weeks.parse_week("2026-W11")
    oldest = weeks.label(monday - timedelta(days=7 * 51))
    beyond = weeks.label(monday - timedelta(days=7 * 52))
    answer = world.get("/v1/leak-report", week=oldest)
    assert answer["previous_week"] is None and answer["cost"]["priced"] == 0
    refused = world.client.get("/v1/leak-report", params={"week": beyond}, headers=world.headers)
    assert _error(refused, 403, "allowance_reached")["details"]["required_plan"] is None


def test_every_history_allowance_fits_the_archive() -> None:
    feature = CATALOG["leak_report.history"]
    for entitlement in (feature.free, feature.premium, feature.pro):
        assert entitlement.limit is not None and entitlement.limit <= limits.HISTORY_MAX_WEEKS


# --------------------------------------------------------------- flags and weeks
def test_visitor_401_and_each_flag_off_404(world: LeakWorld) -> None:
    for path in ("/v1/leak-report", "/v1/leak-report/breakdown"):
        _error(world.client.get(path), 401, "not_authenticated")
    for flag in ("leak_report", "snapshot_archive"):
        set_flags(world.app, **{flag: False})
        for path in ("/v1/leak-report", "/v1/leak-report/breakdown"):
            for headers in ({}, world.headers):
                with statements(world.app) as seen:
                    response = world.client.get(path, params=W11, headers=headers)
                body = _error(response, 404, "feature_disabled")
                assert body["details"] == {"flag": flag}
                assert _touches(seen, ("bets", "bet_legs", "users", *ARCHIVE_TABLES)) == []
        set_flags(world.app, **{flag: True})


INVALID_WEEKS = (
    ("2026-11", "invalid_week"),
    ("2026-W54", "invalid_week"),
    ("2026-W00", "invalid_week"),
    ("W11", "invalid_week"),
    ("2026-W12", "week_in_future"),
    ("2027-W01", "week_in_future"),
)


def test_invalid_and_future_weeks_answer_422(world: LeakWorld) -> None:
    # One world for every case (building it is most of the time).
    for week, code in INVALID_WEEKS:
        for path in ("/v1/leak-report", "/v1/leak-report/breakdown"):
            response = world.client.get(path, params={"week": week}, headers=world.headers)
            _error(response, 422, code)


def test_the_current_week_is_the_default(world: LeakWorld) -> None:
    assert world.get("/v1/leak-report") == HEADLINE_W11


# ------------------------------------------------------------------ the bet cap
def test_a_week_over_the_cap_gives_results_and_no_prices(world: LeakWorld) -> None:
    extra = limits.MAX_BETS_PER_WEEK + 1 - len(world.bets) + 1  # B12 is in W10
    with world.app.state.session_factory() as db:
        add_leak_bets(db, world.user_id, [_straight(f"C{i}", 100, PREGAME) for i in range(extra)])
        db.commit()
    with statements(world.app) as seen:
        headline = world.get("/v1/leak-report", **W11)
        breakdown = world.get("/v1/leak-report/breakdown", **W11)
    assert headline["bets_count"] == limits.MAX_BETS_PER_WEEK + 1
    assert headline["cost"] == {"status": "too_many_bets"} | {
        k: None for k in HEADLINE_W11["cost"] if k != "status"
    }
    assert headline["clv"] == {"status": "too_many_bets"} | {
        k: None for k in HEADLINE_W11["clv"] if k != "status"
    }
    results = headline["results"]
    assert (results["settled"], results["pending"], results["sample"]) == (8 + extra, 3, 7 + extra)
    assert Decimal(str(results["staked"])) == Decimal("130") + 10 * extra
    assert Decimal(str(results["profit"])) == Decimal("12.42") + extra
    assert breakdown["bets_status"] == "too_many_bets" and breakdown["bets"] == []
    assert breakdown["by_bet_type"][0]["bets"] == 10 + extra
    assert _touches(seen, ("bet_legs", *ARCHIVE_TABLES)) == []


# ------------------------------------------------------- statements and memory
def test_statements_for_the_fixture_week_stay_under_the_formula(world: LeakWorld) -> None:
    breakdown = world.get("/v1/leak-report/breakdown", **W11)
    read = [b for b in breakdown["bets"] if b["cost_reason"] not in PLACED_READ]
    from .test_leak_report import _event_of

    names = {v: k for k, v in world.bets.items()}
    events = {_event_of(world, names[b["bet_id"]]) for b in read}
    with statements(world.app) as seen:
        world.get("/v1/leak-report/breakdown", **W11)
    ceiling = 20 + 12 * len(read) + 17 * len(events)
    print(f"statements: {len(seen)} for {len(read)} placement reads on {len(events)} events")
    assert len(seen) <= ceiling, (len(seen), ceiling)


def test_peak_memory_of_a_full_week_stays_under_32_mb(world: LeakWorld) -> None:
    events = (PREGAME, PREGAME_2, OTHER_PREGAME)
    moments = (100, 400, 3000, 5160)
    headers = auth_headers(world.client, "grace@example.test")
    with world.app.state.session_factory() as db:
        grace = user_id_of(db, "grace@example.test")
        specs = [
            _straight(
                f"M{i}", moments[i % 4], events[i % 3], status="pending", result=None, profit=None
            )
            for i in range(limits.MAX_BETS_PER_WEEK)
        ]
        add_leak_bets(db, grace, specs)
        db.commit()
    tracemalloc.start()
    started = time.perf_counter()
    try:
        response = world.client.get(
            "/v1/leak-report/breakdown",
            params={**W11, "provenance": "true"},
            headers=headers,
        )
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    assert len(response.json()["bets"]) == limits.MAX_BETS_PER_WEEK
    print(f"peak {peak / 2**20:.1f} MiB, {elapsed:.2f} s, {len(response.content)} bytes")
    assert peak < 32 * 2**20, peak


# ------------------------------------------------------- slots, exclusivity, rate
def test_both_build_slots_taken_answers_429_busy(
    world: LeakWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "LEAK_BUILD_WAIT_SECONDS", 0)
    portal = world.client.portal
    assert portal is not None
    held: list[anyio.Semaphore] = []

    async def take_both() -> None:
        slots = anyio.Semaphore(limits.LEAK_BUILDS_AT_ONCE)
        world.app.state.leak_slots = slots
        for _ in range(limits.LEAK_BUILDS_AT_ONCE):
            slots.acquire_nowait()
        held.append(slots)

    async def give_back() -> None:
        for _ in range(limits.LEAK_BUILDS_AT_ONCE):
            held[0].release()

    portal.call(take_both)
    response = world.client.get("/v1/leak-report", params=W11, headers=world.headers)
    body = _error(response, 429, "leak_report_busy")
    assert response.headers["Retry-After"] == "2" and body["details"] == {"retry_after_seconds": 2}
    portal.call(give_back)
    assert world.get("/v1/leak-report", **W11) == HEADLINE_W11


def test_the_leak_slot_is_taken_before_the_provenance_slot() -> None:
    """A request waiting for a leak slot holds none of P0.2's provenance slots: FastAPI
    resolves the parameters in order, and ``slot`` comes before ``prov``."""
    for handler in (leak_router.get_leak_report, leak_router.get_leak_report_breakdown):
        names = list(inspect.signature(handler).parameters)
        assert names.index("slot") < names.index("prov"), handler.__name__


def test_a_second_build_by_the_same_user_answers_429(make_app: AppFactory) -> None:
    from oddvex_api.ratelimit import _in_progress

    with leak_world_on(make_app, ControlledProvider(), rate_limit_enabled=True) as world:
        counter = _in_progress(world.app, "leak_report")
        assert counter.enter(world.user_id, 1)
        try:
            response = world.client.get("/v1/leak-report", params=W11, headers=world.headers)
            _error(response, 429, "rate_limited")
        finally:
            counter.leave(world.user_id)
        assert world.get("/v1/leak-report", **W11) == HEADLINE_W11


def test_the_13th_build_in_a_minute_answers_429(make_app: AppFactory) -> None:
    with leak_world_on(make_app, ControlledProvider(), rate_limit_enabled=True) as world:
        # The bucket's counter on a frozen clock (the app creates it the same way on first
        # use): no wall clock decides what falls inside the minute.
        now = [1_000_000.0]
        name = "leak_report:rate_limit_leak_report_per_minute"
        limiters = getattr(world.app.state, "user_limiters", None) or {}
        limiters[name] = SlidingWindowRateLimiter(60, clock=lambda: now[0])
        world.app.state.user_limiters = limiters
        week = {"week": "2026-W09"}  # no bets: each build is quick
        for _ in range(12):
            world.get("/v1/leak-report", **week)
        response = world.client.get("/v1/leak-report", params=week, headers=world.headers)
        _error(response, 429, "rate_limited")
        assert int(response.headers["Retry-After"]) == 60
        # The breakdown counts in the same bucket.
        breakdown = world.client.get(
            "/v1/leak-report/breakdown", params=week, headers=world.headers
        )
        _error(breakdown, 429, "rate_limited")
        # A minute later the first build has left the window.
        now[0] += 60
        assert world.get("/v1/leak-report", **week)["week"] == "2026-W09"


# --------------------------------------------------------- the retention prune
def test_figures_survive_the_retention_prune(world: LeakWorld) -> None:
    before = world.get("/v1/leak-report/breakdown", **W11)
    headline = world.get("/v1/leak-report", **W11)
    # Nine days on: past the 7-day keep of the full-resolution rows, and more than 7 days
    # after the week ended (Monday 2026-03-16), so the answer says placement captures may
    # have been pruned.
    world.provider.current = world.provider.current + timedelta(days=9)
    summary = prune_archive(
        world.app.state.engine, world.provider, world.app.state.settings, force=True
    )
    assert summary is not None and summary.status == "ok" and summary.rows_deleted > 0
    after = world.get("/v1/leak-report/breakdown", **W11)
    after_headline = world.get("/v1/leak-report", **W11)
    assert after["bets"] == before["bets"] and after["by_bet_type"] == before["by_bet_type"]
    for section in ("cost", "results", "clv"):
        assert after_headline[section] == headline[section], section
    assert after_headline["placement_pruning_possible"] is True


#: The anchor-limit world: the NHL game (21:00) captured ten times (seconds after T0,
#: quote table): the first, the close (20:55) and the last are always kept by the prune;
#: the seven between 19:32 and 19:44 compete for P0.1's six bet anchors.
ANCHOR_CAPTURES = (
    (0, 0),
    (120, 0),
    (240, 0),
    (360, 360),
    (480, 360),
    (600, 360),
    (720, 360),
    (840, 360),
    (5100, 5100),
    (5520, 5520),
)


def test_placement_figures_lost_to_the_anchor_limit_say_so(make_app: AppFactory) -> None:
    """Two users whose bets cover seven distinct captures of one game: P0.1's prune keeps
    six of them (one vote per user, split over that user's captures; ties to the earlier
    capture). Ada's three captures weigh 1/3 each, Grace's four 1/4 each, so Grace's last
    one (19:44) loses. After the 7-day reduction her bet on it says ``archive_pruned``;
    every other figure, and every CLV figure, is unchanged."""
    world_provider = ControlledProvider()
    app = make_app(provider=world_provider, **ARCHIVE_SETTINGS)
    with TestClient(app) as client:
        set_flags(app, snapshot_archive=True, leak_report=True)
        for offset, quotes in ANCHOR_CAPTURES:
            capture_at(app, world_provider, offset, quotes)
        world_provider.current = REPORT_NOW
        ada, grace = auth_headers(client, ADA), auth_headers(client, GRACE)
        with app.state.session_factory() as db:
            ada_bets = add_leak_bets(
                db,
                user_id_of(db, ADA),
                [_straight(f"A{t}", t + 30, PREGAME) for t in (120, 240, 360)],
            )
            grace_bets = add_leak_bets(
                db,
                user_id_of(db, GRACE),
                [_straight(f"G{t}", t + 30, PREGAME) for t in (480, 600, 720, 840)],
            )
            db.commit()

        def per_bet(headers: dict[str, str]) -> dict[str, dict[str, Any]]:
            response = client.get("/v1/leak-report/breakdown", params=W11, headers=headers)
            assert response.status_code == 200, response.text
            return {row["bet_id"]: row for row in response.json()["bets"]}

        before = {**per_bet(ada), **per_bet(grace)}
        assert all(row["overpaid"] is not None for row in before.values()), before
        assert all(row["clv"] is not None for row in before.values()), before

        world_provider.current = REPORT_NOW + timedelta(days=9)
        summary = prune_archive(app.state.engine, world_provider, app.state.settings, force=True)
        assert summary is not None and summary.status == "ok" and summary.rows_deleted > 0
        after = {**per_bet(ada), **per_bet(grace)}

    lost = grace_bets["G840"]
    assert (after[lost]["cost_reason"], after[lost]["overpaid"]) == ("archive_pruned", None)
    assert after[lost]["best"] is None and after[lost]["best_overall"] is None
    for bet_id in [*ada_bets.values(), *grace_bets.values()]:
        for key in ("clv", "clv_reason", "close"):
            assert after[bet_id][key] == before[bet_id][key], (bet_id, key)
        if bet_id != lost:
            assert after[bet_id] == before[bet_id], bet_id


# ----------------------------------------------------------- F02 corrections
def _week_results(inbox: Any, week: str) -> dict[str, Any]:
    response = inbox.client.get("/v1/leak-report", params={"week": week}, headers=inbox.headers)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()["results"]
    return found


def test_report_follows_inbox_corrections(make_settings: SettingsFactory) -> None:
    for inbox in scenario_world(make_settings, "misgrade", **ARCHIVE_SETTINGS):
        set_flags(inbox.app, snapshot_archive=True, leak_report=True)
        bet_id = inbox.bet_id("fx-grade-0001")
        week = weeks.label(weeks.monday_of(_placed(inbox.bet(bet_id)["placed_at"])))
        before = _week_results(inbox, week)
        (exception,) = inbox.inbox()["exceptions"]
        resolution = inbox.act(exception["id"], "correct")
        corrected = _week_results(inbox, week)
        # The mis-graded bet: lost (-25.00) in the record, won (+22.73) at the source.
        change = Decimal(str(corrected["profit"])) - Decimal(str(before["profit"]))
        assert change == Decimal("47.73")
        inbox.revert(resolution["id"])
        assert _week_results(inbox, week) == before


def _placed(text: str) -> Any:
    from datetime import datetime

    return datetime.fromisoformat(text.replace("Z", "+00:00"))
