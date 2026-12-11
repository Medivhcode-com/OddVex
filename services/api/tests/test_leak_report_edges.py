"""F03 Leak Report, review round 1: placement times the archive cannot have settled yet, the
edges of the close, the count of bets at or above the best price, and when the answer
warns that the prune may have reduced the week's placement captures.

Synthetic only: the quotes of ``leak_support`` (every expected figure is worked by hand in
the comments below).
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.bets.storage import user_odds
from oddvex_api.providers import Event
from oddvex_api.quant import leak
from oddvex_api.quant.odds import american_to_decimal

from .archive_support import ARCHIVE_SETTINGS, PREGAME, PREGAME_2, T0
from .conftest import AppFactory, auth_headers
from .fakes import ControlledProvider
from .leak_support import (
    REPORT_NOW,
    LeakBet,
    add_leak_bets,
    capture_at,
    capture_leak_world,
    user_id_of,
)
from .test_leak_report import set_flags

EVE = "eve@example.test"
W11 = {"week": "2026-W11"}


def _ml(
    name: str, seconds: int, event_id: str, stake: str, price: str, book: str = "northline"
) -> LeakBet:
    leg = {"event_id": event_id, "market": "moneyline", "outcome_key": "home"}
    return LeakBet(name, seconds, "straight", [leg], stake, price, "pending", None, None, book)


class World:
    def __init__(self, client: TestClient, app: FastAPI, provider: ControlledProvider) -> None:
        self.client, self.app, self.provider = client, app, provider
        self.headers = auth_headers(client, EVE)
        self.bets: dict[str, str] = {}

    def add(self, bets: list[LeakBet]) -> None:
        with self.app.state.session_factory() as db:
            self.bets = add_leak_bets(db, user_id_of(db, EVE), bets)
            db.commit()

    def get(self, path: str, **params: str) -> Any:
        response = self.client.get(path, params=params, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()

    def rows(self) -> dict[str, dict[str, Any]]:
        names = {bet_id: name for name, bet_id in self.bets.items()}
        body = self.get("/v1/leak-report/breakdown", **W11)
        return {names[row["bet_id"]]: row for row in body["bets"]}

    def at(self, seconds: int) -> None:
        self.provider.current = T0 + timedelta(seconds=seconds)


@contextmanager
def world_on(make_app: AppFactory, provider: ControlledProvider) -> Iterator[World]:
    app = make_app(provider=provider, **ARCHIVE_SETTINGS)
    with TestClient(app) as client:
        set_flags(app, snapshot_archive=True, leak_report=True, calculation_provenance=True)
        yield World(client, app, provider)


def _quote(row: dict[str, Any] | None) -> tuple[str, int] | None:
    return None if row is None else (row["sportsbook"]["key"], row["price"]["american"])


def _figures(row: dict[str, Any]) -> tuple[Any, ...]:
    return (row["cost_reason"], row["overpaid"], _quote(row["best"]))


# ------------------------------------------------- placement times not settled yet
#: Seconds after T0 of each bet's placement (all on the NHL game, moneyline home).
#: A1 placed after the 19:36 capture; A2 recorded 300 s ahead of the clock at 19:36:40;
#: E1 at the very instant of the NHL close (20:55:00), E2 one second before it; E3 a $1
#: bet a hair below the best price.
EDGE_BETS = [
    _ml("A1", 380, PREGAME, "10.00", "1.800000"),
    _ml("A2", 700, PREGAME, "100.00", "1.800000"),
    _ml("E1", 5100, PREGAME, "10.00", "1.769231", "summit"),
    _ml("E2", 5099, PREGAME, "10.00", "1.800000"),
    _ml("E3", 100, PREGAME, "1.00", "1.830000"),
]


def test_a_placement_is_priced_only_once_no_later_capture_can_change_it(
    make_app: AppFactory,
) -> None:
    """A bet's cost is read only when the archive holds a capture taken after its
    placement: until then no figure is given (``placed_in_future`` while the recorded
    time is ahead of the clock, ``awaiting_capture`` after it), so a figure, once given,
    never changes with a later capture."""
    with world_on(make_app, ControlledProvider()) as world:
        capture_at(world.app, world.provider, 0, 0)
        capture_at(world.app, world.provider, 360, 360)
        world.at(400)
        world.add(EDGE_BETS)

        rows = world.rows()
        # A1 (19:36:20) is after the latest capture (19:36:00): the next capture could
        # still be taken before it, so it waits.
        assert _figures(rows["A1"]) == ("awaiting_capture", None, None)
        assert rows["A1"]["clv_reason"] == "not_closed"
        # A2, E1 and E2 are recorded later than the clock (19:36:40): no read at all.
        for name in ("A2", "E1", "E2"):
            assert _figures(rows[name]) == ("placed_in_future", None, None), name
            assert (rows[name]["clv_reason"], rows[name]["clv"]) == ("placed_in_future", None)
        headline = world.get("/v1/leak-report", **W11)
        assert {"reason": "placed_in_future", "count": 3} in headline["cost"]["reasons"]
        assert {"reason": "awaiting_capture", "count": 1} in headline["cost"]["reasons"]
        assert {"reason": "placed_in_future", "count": 3} in headline["clv"]["reasons"]

        # A capture at 19:38:20 with other quotes (the 20:01 table), still before A2's
        # recorded time; the clock moves to 19:38:40.
        capture_at(world.app, world.provider, 500, 1860)
        world.at(520)
        rows = world.rows()
        # A1 is now priced from the 19:36 capture: northline -115 = 1.869565;
        # 10 x (1 - 1.8 / 1.869565) = 0.372 -> $0.37.
        a1 = _figures(rows["A1"])
        assert a1 == (None, 0.37, ("northline", -115))
        for name in ("A2", "E1", "E2"):
            assert _figures(rows[name]) == ("placed_in_future", None, None), name

        # The rest of the day's captures; the report's clock at 21:10.
        for offset in (1860, 5100, 5520):
            capture_at(world.app, world.provider, offset, offset)
        world.provider.current = REPORT_NOW
        rows = world.rows()
        # A1 has not changed.
        assert _figures(rows["A1"]) == a1
        # A2 from the 19:38:20 capture: summit -122 = 1.819672; 100 x (1 - 1.8 /
        # 1.819672) = 1.081 -> $1.08.
        assert _figures(rows["A2"]) == (None, 1.08, ("summit", -122))
        # E1 placed at the instant of the 20:55 capture: priced from it (summit -130 =
        # 1.769231, the bet's own price: $0.00), and a bet placed at the closing capture's
        # time is not before the close.
        assert _figures(rows["E1"]) == (None, 0.0, ("summit", -130))
        assert (rows["E1"]["clv_reason"], rows["E1"]["clv"]) == ("placed_after_close", None)
        # E2, one second earlier: no capture within 840 s before it (20:01 is 3,239 s
        # back), but before the close: CLV 1.8 / 1.769231 - 1 = 0.017391.
        assert _figures(rows["E2"]) == ("archive_gap", None, None)
        assert (rows["E2"]["clv_reason"], rows["E2"]["clv"]) == (None, 0.017391)
        # E3: $1 at 1.83 against northline -120 = 1.833333: 1 x (1 - 1.83 / 1.833333) =
        # 0.0018 -> $0.00, but the price was below the best.
        assert _figures(rows["E3"]) == (None, 0.0, ("northline", -120))

        cost = world.get("/v1/leak-report", **W11)["cost"]
        # Priced: A1, A2, E1, E3. At or above the best price: E1 only (E3 rounds to $0.00
        # but paid less than the best price).
        assert (cost["priced"], cost["at_or_better"], cost["overpaid"]) == (4, 1, 1.45)
        assert cost["reasons"] == [{"reason": "archive_gap", "count": 1}]

        # One more capture changes nothing already given.
        capture_at(world.app, world.provider, 6060, 5520)
        world.provider.current = REPORT_NOW + timedelta(seconds=120)
        again = world.rows()
        for name in ("A1", "A2", "E1", "E2", "E3"):
            assert _figures(again[name]) == _figures(rows[name]), name


# ------------------------------------------------- a bet at exactly the best price
def test_a_bet_entered_at_the_best_price_is_at_it_whatever_its_rounding(
    make_app: AppFactory,
) -> None:
    """A price is recorded to 6 decimal places, rounded half up: -120 (1.8333...) as
    1.833333 and -115 (1.869565217...) as 1.869565, both a little below the quote they
    were taken at. A bet entered at exactly the best price is still at it: $0.00 above it
    even at a $30,000 stake, and counted at or above it. One a millionth below is not."""
    with world_on(make_app, ControlledProvider()) as world:
        capture_leak_world(world.app, world.provider)
        world.provider.current = REPORT_NOW
        below = str(user_odds("-120", "american") - Decimal("0.000001"))
        world.add(
            [
                # Placed 19:31:40, priced from the 19:30 capture: northline -120.
                _ml("R1", 100, PREGAME, "30000.00", str(user_odds("-120", "american"))),
                # Placed 19:36:40, priced from the 19:36 capture: northline -115.
                _ml("R2", 400, PREGAME, "30000.00", str(user_odds("-115", "american"))),
                # 1.833332 against -120: 30000 x (1 - 1.833332 / 1.833333) = 0.0164 -> $0.02.
                _ml("R3", 100, PREGAME, "30000.00", below),
            ]
        )
        rows = world.rows()
        assert _figures(rows["R1"]) == (None, 0.0, ("northline", -120))
        assert _figures(rows["R2"]) == (None, 0.0, ("northline", -115))
        assert _figures(rows["R3"]) == (None, 0.02, ("northline", -120))
        assert rows["R1"]["your_price"]["american"] == rows["R1"]["best"]["price"]["american"]
        cost = world.get("/v1/leak-report", **W11)["cost"]
        assert (cost["priced"], cost["at_or_better"], cost["overpaid"]) == (3, 2, 0.02)


#: Every whole American price from -10000 to +10000 a sportsbook can quote.
_AMERICAN = [*range(-10000, -99), *range(100, 10001)]


def test_every_quoted_price_as_recorded_is_the_price_a_bet_entered_at_it_holds() -> None:
    """The class behind the case above: for every American price, the archive's quote put
    at the recorded precision (``leak.as_recorded``) is exactly what a bet entered at that
    price holds (``user_odds``), so the comparison never sees a rounding gap."""
    wrong = [
        a
        for a in _AMERICAN
        if leak.as_recorded(american_to_decimal(a)) != user_odds(str(a), "american")
    ]
    assert wrong == []


def _at_price_week(american: int, stake: str) -> dict[str, Any]:
    quotes = [
        [
            "northline",
            "open",
            "2026-03-14T19:29:00Z",
            [["home", None, american], ["away", None, 100]],
        ]
    ]
    clock = {
        "now": "2026-03-14T19:30:00Z",
        "threshold_status": "upcoming",
        "stale_after_seconds": 900,
        "score_updated_at": None,
    }
    bet = {
        "id": "x",
        "bet_type": "straight",
        "status": "pending",
        "result": None,
        "stake": stake,
        "profit": None,
        "price": str(user_odds(str(american), "american")),
        "placement_reason": None,
        "close_reason": None,
        "leg": {"market": "moneyline", "outcome_key": "home", "line": None},
        "placement": {"quotes": quotes, "clock": clock},
        "close": {"quotes": quotes, "clock": clock},
    }
    return leak.week([bet], ["northline"], [["northline", "northline"]], 200, 840)


@pytest.mark.parametrize("american", [-120, -115, -145, -170, -210, -110, -130, 105, 120])
def test_a_large_bet_at_the_best_price_and_at_the_close_pays_nothing_and_gives_clv_zero(
    american: int,
) -> None:
    """$30,000 at the best price at placement, which is also the best close: $0.00 above
    it, counted at or above it, and a CLV of exactly +0 (never -0.0, which a client would
    show as a negative zero)."""
    out = _at_price_week(american, "30000.00")
    assert (out["cost_overpaid"], out["cost_at_or_better"], out["cost_priced"]) == (0.0, 1, 1)
    assert out["bet_overpaid"] == [0.0]
    clv = out["bet_clvs"][0]
    assert clv == 0.0 and math.copysign(1.0, clv) == 1.0, clv
    assert out["clv_average"] == 0.0 and math.copysign(1.0, out["clv_average"]) == 1.0
    assert out["clv_beat_close"] == 0


# ---------------------------------------------------------------- the close's edges
class LaggingProvider(ControlledProvider):
    """The controlled provider, but the NHL game still says ``upcoming`` until
    :attr:`lag_until`, after its 21:00 start (a feed slow to update a status)."""

    lag_until = T0 + timedelta(seconds=5500)

    def _apply(self, event: Event | None) -> Event | None:
        found = super()._apply(event)
        if found is not None and found.id == PREGAME and self.current < self.lag_until:
            upcoming = {"status": "upcoming", "score": None, "period_text": None}
            return found.model_copy(update={**upcoming, "score_updated_at": None})
        return found


def test_a_close_is_claimed_only_for_a_game_seen_starting(make_app: AppFactory) -> None:
    """The NHL game is captured ``upcoming`` at 21:01 (after its 21:00 start) and live at
    21:02: its last ``upcoming`` capture is after the start, so no close is claimed, and
    the reason says the status lagged, not that no capture was taken before the start. The
    MLB game leaves the feed after 19:36 and is never seen in play (postponed, cancelled
    or not captured live): no close is claimed for it either."""
    with world_on(make_app, LaggingProvider()) as world:
        for offset, table in ((0, 0), (360, 360)):
            capture_at(world.app, world.provider, offset, table)
        world.provider.hide(PREGAME_2)
        for offset, table in ((1860, 1860), (5100, 5100), (5460, 5100), (5520, 5520)):
            capture_at(world.app, world.provider, offset, table)
        world.provider.current = REPORT_NOW
        world.add(
            [
                _ml("L1", 100, PREGAME, "10.00", "1.800000"),
                _ml("L2", 100, PREGAME_2, "10.00", "1.800000"),
            ]
        )
        rows = world.rows()
        # L1: the 20:55 capture is 5 minutes before the start, but the game still showed
        # as not started at 21:01, so the last capture before the start cannot be told.
        assert (rows["L1"]["clv_reason"], rows["L1"]["clv"]) == (
            "start_time_passed_upcoming",
            None,
        )
        assert (rows["L2"]["clv_reason"], rows["L2"]["clv"]) == ("start_not_seen", None)
        # The cost side is unaffected: both priced from the 19:30 capture.
        assert rows["L1"]["cost_reason"] is None and rows["L2"]["cost_reason"] is None


# ------------------------------------------------------- the prune warning's timing
@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # 6 days 23:40 after the week started: the earliest capture a bet of the week can
        # be priced from (14 minutes before Monday 00:00) is not yet 7 days old.
        (datetime(2026, 3, 15, 23, 40, tzinfo=UTC), False),
        # 6 days 23:50: it may be (the prune reduces a game 7 days after its last row).
        (datetime(2026, 3, 15, 23, 50, tzinfo=UTC), True),
    ],
)
def test_the_prune_warning_starts_seven_days_after_the_week_starts(
    make_app: AppFactory, now: datetime, expected: bool
) -> None:
    with world_on(make_app, ControlledProvider()) as world:
        capture_at(world.app, world.provider, 0, 0)
        world.add([_ml("P1", 100, PREGAME, "10.00", "1.800000")])
        world.provider.current = now
        headline = world.get("/v1/leak-report", **W11)
        assert headline["placement_pruning_possible"] is expected
