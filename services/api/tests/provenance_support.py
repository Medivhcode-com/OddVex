"""Synthetic fixtures for calculation provenance (P0.2).

``BASELINE_CASES`` is one request per case, at least one for each of the 21 operations in
scope. The board cases read ``SyntheticProvider(seed=20260101)`` at ``FROZEN_NOW`` (or at a
later clock for the value screen); the tracker cases read an account built through the API
by :func:`build_tracker_accounts`, in which every bet has an explicit, distinct
``placed_at`` and every settlement an explicit, distinct ``settled_at`` derived from
``FROZEN_NOW``. Only generated ids, ``created_at`` and ``updated_at`` vary between runs; they
are replaced by placeholders before a tracker body is compared (:func:`normalize`).

At most two bets of an account have a closing price on every leg: the summary's mean CLV is
a float sum over bets in load order, and IEEE addition of two numbers does not depend on
their order.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

FROZEN_NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
#: A clock at which the value screen has rows of a different event set.
LATER_NOW = FROZEN_NOW + timedelta(hours=13)
SEED = 20260101
PASSWORD = "correct-horse-battery"
BASELINE_DIR = Path(__file__).parent / "provenance_data" / "baseline"

#: Event and player ids of the synthetic provider at ``FROZEN_NOW`` (checked by a test).
EVENT_UPCOMING = "evt_nba_20260315_0"
EVENT_SOCCER = "evt_soccer_20260315_0"
EVENT_LIVE = "evt_nba_20260314_3"
EVENT_FINAL = "evt_nba_20260311_0"
EVENT_FINAL_2 = "evt_nfl_20260311_0"
PLAYER = "plr_nba_hct_1"


def at(minutes_before: int) -> str:
    """A fixture time, ``minutes_before`` whole minutes before ``FROZEN_NOW``."""
    return (FROZEN_NOW - timedelta(minutes=minutes_before)).isoformat().replace("+00:00", "Z")


DAY = 24 * 60


@dataclass(frozen=True)
class Case:
    name: str
    operation: str
    method: str = "GET"
    path: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)
    body: Mapping[str, Any] | None = None
    #: ``None``: public. ``"main"``, ``"partial"`` or ``"sync"``: the tracker account.
    account: str | None = None
    #: ``"frozen"`` or ``"later"``: the provider clock of the app.
    clock: str = "frozen"
    #: A write of the account build whose response is the case (no request of its own).
    captured: str | None = None

    @property
    def tracker(self) -> bool:
        return self.account is not None


_BOARD_CASES = [
    Case("events_all", "list_events", path="/v1/events"),
    Case("event_upcoming", "get_event", path=f"/v1/events/{EVENT_UPCOMING}"),
    Case("event_final", "get_event", path=f"/v1/events/{EVENT_FINAL}"),
    Case("event_soccer", "get_event", path=f"/v1/events/{EVENT_SOCCER}"),
    *[
        Case(
            f"odds_upcoming_{market}",
            "get_event_odds",
            path=f"/v1/events/{EVENT_UPCOMING}/odds",
            params={"market": market},
        )
        for market in ("moneyline", "spread", "total")
    ],
    Case("odds_soccer", "get_event_odds", path=f"/v1/events/{EVENT_SOCCER}/odds"),
    Case("odds_live", "get_event_odds", path=f"/v1/events/{EVENT_LIVE}/odds"),
    Case("odds_final", "get_event_odds", path=f"/v1/events/{EVENT_FINAL}/odds"),
    Case(
        "history_upcoming",
        "get_event_line_history",
        path=f"/v1/events/{EVENT_UPCOMING}/line-history",
    ),
    Case(
        "history_upcoming_spread",
        "get_event_line_history",
        path=f"/v1/events/{EVENT_UPCOMING}/line-history",
        params={"market": "spread"},
    ),
    Case("value_frozen", "list_value", path="/v1/value"),
    Case("value_later", "list_value", path="/v1/value", params={"limit": 200}, clock="later"),
    Case("props_all", "list_props", path="/v1/props"),
    Case("props_nba", "list_props", path="/v1/props", params={"league": "nba"}),
    Case("player", "get_player", path=f"/v1/players/{PLAYER}"),
    *[
        Case(
            f"player_props_{window}_{split}",
            "get_player_props",
            path=f"/v1/players/{PLAYER}/props",
            params={"window": window, "split": split},
        )
        for window, split in (
            ("5", "all"),
            ("10", "all"),
            ("20", "all"),
            ("season", "all"),
            ("10", "home"),
            ("10", "away"),
            ("season", "vs_opponent"),
        )
    ],
    Case(
        "player_props_rebounds",
        "get_player_props",
        path=f"/v1/players/{PLAYER}/props",
        params={"market": "rebounds"},
    ),
]

_CALCULATOR_CASES = [
    Case("calc_convert", "quant_convert", "POST", "/v1/quant/convert", body={"odds": "+150"}),
    Case(
        "calc_convert_fractional",
        "quant_convert",
        "POST",
        "/v1/quant/convert",
        body={"odds": "5/2", "odds_format": "fractional"},
    ),
    Case("calc_no_vig", "quant_no_vig", "POST", "/v1/quant/no-vig", body={"odds": [-110, -110]}),
    Case(
        "calc_no_vig_three",
        "quant_no_vig",
        "POST",
        "/v1/quant/no-vig",
        body={"odds": [150, 240, 190], "labels": ["Home", "Draw"]},
    ),
    Case(
        "calc_ev",
        "quant_ev",
        "POST",
        "/v1/quant/ev",
        body={"odds": "+150", "win_probability": 0.45, "stake": 25},
    ),
    Case(
        "calc_parlay",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={
            "legs": [
                {"odds": -110, "win_probability": 0.55},
                {"odds": 150, "win_probability": 0.42},
                {"odds": -200, "result": "push"},
            ],
            "stake": 20,
        },
    ),
    Case(
        "calc_parlay_same_event",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={
            "legs": [
                {"odds": -110, "event_id": "e1", "win_probability": 0.5},
                {"odds": 120, "event_id": "e1", "win_probability": 0.4},
            ]
        },
    ),
    Case(
        "calc_parlay_independent",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={
            "legs": [
                {"odds": -110, "event_id": "e1", "win_probability": 0.55},
                {"odds": "+150", "event_id": "e2", "win_probability": 0.42, "label": "Second"},
            ],
            "stake": 20,
        },
    ),
    Case(
        "calc_parlay_all_void",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={"legs": [{"odds": -110, "result": "void"}], "stake": 10},
    ),
    Case(
        "calc_clv",
        "quant_clv",
        "POST",
        "/v1/quant/clv",
        body={"odds": -105, "closing_odds": -120, "closing_opposite_odds": 100},
    ),
    Case(
        "calc_clv_plain",
        "quant_clv",
        "POST",
        "/v1/quant/clv",
        body={"odds": 2.2, "closing_odds": 2.0, "odds_format": "decimal"},
    ),
]

_TRACKER_CASES = [
    Case("bets_list", "list_bets", path="/v1/bets", account="main"),
    Case("bets_list_sync", "list_bets", path="/v1/bets", account="sync"),
    Case(
        "bets_list_pending",
        "list_bets",
        path="/v1/bets",
        params={"status": "pending"},
        account="main",
    ),
    Case("bet_single_won", "get_bet", path="/v1/bets/{single_won}", account="main"),
    Case("bet_parlay_legs", "get_bet", path="/v1/bets/{parlay_legs}", account="main"),
    Case("bet_parlay_override", "get_bet", path="/v1/bets/{parlay_override}", account="main"),
    Case("bet_twenty_legs", "get_bet", path="/v1/bets/{twenty_legs}", account="main"),
    Case("bet_maximum", "get_bet", path="/v1/bets/{maximum}", account="main"),
    Case("bet_cashout", "get_bet", path="/v1/bets/{cashout}", account="main"),
    Case("summary", "get_bet_summary", path="/v1/bets/summary", account="main"),
    Case("analytics", "get_bet_analytics", path="/v1/bets/analytics", account="main"),
    Case("write_create_single", "create_bet", "POST", account="main", captured="create_single_won"),
    Case(
        "write_create_parlay", "create_bet", "POST", account="main", captured="create_parlay_legs"
    ),
    Case(
        "write_create_override",
        "create_bet",
        "POST",
        account="main",
        captured="create_parlay_override",
    ),
    Case("write_update", "update_bet", "PATCH", account="main", captured="update_twenty_legs"),
    Case("write_settle_single", "settle_bet", "POST", account="main", captured="settle_single_won"),
    Case(
        "write_settle_parlay", "settle_bet", "POST", account="main", captured="settle_parlay_legs"
    ),
    Case("write_settle_cashout", "settle_bet", "POST", account="main", captured="settle_cashout"),
    Case("write_auto_settle", "auto_settle_bets", "POST", account="main", captured="auto_settle"),
    Case(
        "write_settle_parlay_partial",
        "settle_bet",
        "POST",
        account="partial",
        captured="settle_parlay_partial",
    ),
    Case("bet_parlay_partial", "get_bet", path="/v1/bets/{parlay_partial}", account="partial"),
]

BASELINE_CASES: list[Case] = [*_BOARD_CASES, *_CALCULATOR_CASES, *_TRACKER_CASES]

# ---------------------------------------------------------- Dollar View (F06)
#: The 18 operations that take ``dollar_view`` (``dollar_view.scope.DOLLAR_OPERATIONS``).
DOLLAR_OPERATIONS = (
    "list_events",
    "get_event",
    "get_event_odds",
    "get_player",
    "get_player_props",
    "list_props",
    "list_value",
    "list_bets",
    "get_bet",
    "create_bet",
    "update_bet",
    "settle_bet",
    "auto_settle_bets",
    "quant_convert",
    "quant_no_vig",
    "quant_ev",
    "quant_parlay",
    "quant_clv",
)
DOLLARS = {"dollar_view": "true"}

_DOLLAR_EXTRA = [
    # Ten legs at 0.2 each: the combined probability, 1.024e-7, prints as 0.0; the amounts
    # use its exact value, so the cost is priced (0.00: 0.2**10 x 5**10 = 1).
    Case(
        "dollars_parlay_tiny",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={
            "legs": [{"odds": 400, "event_id": f"e{i}", "win_probability": 0.2} for i in range(10)]
        },
    ),
    # No probabilities: no fair price for the legs or the combined price.
    Case(
        "dollars_parlay_plain",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={"legs": [{"odds": "5/2", "odds_format": "fractional"}, {"odds": -150}]},
    ),
    Case(
        "dollars_ev_tie",
        "quant_ev",
        "POST",
        "/v1/quant/ev",
        body={"odds": -150, "win_probability": 0.30003},
    ),
    # Long shots, where a probability rounded to 6 places would move the dollars by tens
    # of dollars: the fair price's dollars must restate the fair price shown beside them.
    Case(
        "dollars_no_vig_long_shot",
        "quant_no_vig",
        "POST",
        "/v1/quant/no-vig",
        body={"odds": ["+88736", "-100000"]},
    ),
    Case(
        "dollars_no_vig_long_shot_decimal",
        "quant_no_vig",
        "POST",
        "/v1/quant/no-vig",
        body={"odds": ["900", "1.001"], "odds_format": "decimal"},
    ),
    # Four legs at +400 and 0.15: the combined probability 0.00050625 prints as 0.000506.
    Case(
        "dollars_parlay_rounded_probability",
        "quant_parlay",
        "POST",
        "/v1/quant/parlay",
        body={
            "legs": [{"odds": 400, "event_id": f"e{i}", "win_probability": 0.15} for i in range(4)]
        },
    ),
    Case(
        "dollars_clv_long_shot",
        "quant_clv",
        "POST",
        "/v1/quant/clv",
        body={
            "odds": 1000,
            "closing_odds": 900,
            "closing_opposite_odds": 1.001,
            "odds_format": "decimal",
        },
    ),
]

#: Every ``BASELINE_CASES`` request of the 18 operations (the tracker writes are those of
#: an account built with ``DOLLARS`` on every write), plus seven calculator requests.
DOLLAR_CASES: list[Case] = [
    *[case for case in BASELINE_CASES if case.operation in DOLLAR_OPERATIONS],
    *_DOLLAR_EXTRA,
]

IN_SCOPE_OPERATIONS = (
    "list_events",
    "get_event",
    "get_event_odds",
    "get_event_line_history",
    "list_value",
    "list_props",
    "get_player_props",
    "get_player",
    "list_bets",
    "create_bet",
    "get_bet",
    "update_bet",
    "settle_bet",
    "auto_settle_bets",
    "get_bet_summary",
    "get_bet_analytics",
    "quant_convert",
    "quant_no_vig",
    "quant_ev",
    "quant_parlay",
    "quant_clv",
)

#: Operations that feature items added to the scope after P0.2, each behind its own flag,
#: with the cases that exercise them. They are not in the baseline (it records the answers
#: from before P0.2); the done-when module compares their bodies without the
#: ``provenance`` members with the same build's default answer instead.
ITEM_FLAGS = (
    "check_my_bet",
    "leak_report",
    "snapshot_archive",
    "consensus_stress",
    "trend_stress",
    "onboarding",
    "profile_settings",
)
ITEM_OPERATIONS = (
    "check_bet_slip",
    "get_leak_report",
    "get_leak_report_breakdown",
    "get_bet_placement_prices",
    "propose_onboarding",
)
ITEM_CASES: list[Case] = [
    # F01: three priced legs of three games (a total, a moneyline and a spread), with the
    # caller's sportsbooks, so the combined price is priced; and a parlay with one leg
    # that cannot be priced, so the combined price is not.
    Case(
        "check_slip_priced",
        "check_bet_slip",
        "POST",
        "/v1/check-my-bet",
        params={"books": "northline,cardinal"},
        body={
            "text": "Brightwater Rovers/Dunhallow Town Over 2.5 -107\n"
            "Borealis Bay Starlings ML -106 (vs Snowmere Sextants)\n"
            "Ironvale Anvils -3.5 -105 vs Northgate Gales\n"
            "Stake $10"
        },
        account="main",
    ),
    Case(
        "check_slip_unpriced",
        "check_bet_slip",
        "POST",
        "/v1/check-my-bet",
        body={
            # A line not offered (priced by check.leg, which refuses it), a priced leg, and
            # a leg whose number the grammar does not read (check.unpriced_leg).
            "text": "Sunhaven Skylarks +2.5 -150 vs Marrow Point Beacons\n"
            "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\n"
            "Port Sable Lanterns 5.5 -110 vs Emberton Cinders"
        },
        account="main",
    ),
    # F03: the Leak Report of account "leak" (build_leak_account), whose archive holds
    # captures from 17:30 to 19:02 and twelve priced single bets, so every interval has
    # bounds; and the placement prices of one of its bets.
    Case("leak_headline", "get_leak_report", path="/v1/leak-report", account="leak"),
    Case(
        "leak_breakdown",
        "get_leak_report_breakdown",
        path="/v1/leak-report/breakdown",
        account="leak",
    ),
    Case(
        "leak_placement_prices",
        "get_bet_placement_prices",
        path="/v1/bets/{leak_bet}/placement-prices",
        account="leak",
    ),
    # F09: the value screen with each row's consensus stress test (``list_value`` is in
    # the P0.2 scope already; the ``stress`` member is new, so it has no baseline file).
    Case("value_stress", "list_value", path="/v1/value", params={"stress": "true"}),
    # F10 Trend Stress Test: the window-5 shots log of the NHL player has both flags fire.
    Case(
        "player_props_trend",
        "get_player_props",
        path="/v1/players/plr_nhl_frh_1/props",
        params={"market": "shots", "window": "5", "trend_stress": "true"},
    ),
    # F14: the unit size proposed from the mock sync account's ten imported bets, and from
    # one slip.
    Case(
        "onboarding_bets",
        "propose_onboarding",
        "POST",
        "/v1/me/onboarding/proposal",
        body={"source": "bets"},
        account="sync",
    ),
    Case(
        "onboarding_slip",
        "propose_onboarding",
        "POST",
        "/v1/me/onboarding/proposal",
        body={
            "source": "slip",
            "text": "Winterbourne Lodestars ML -120 (vs Frostholm Glaciers)\nStake $25\n"
            "Book: Northline",
        },
        account="main",
    ),
]


# ------------------------------------------------------------- the accounts
def _leg(odds: Any, **extra: Any) -> dict[str, Any]:
    return {
        "selection": extra.pop("selection", "Fixture selection"),
        "market": "moneyline",
        "odds": odds,
        **extra,
    }


def _structured(event_id: str, outcome: str, odds: int) -> dict[str, Any]:
    return {
        "selection": f"{event_id} {outcome}",
        "market": "moneyline",
        "event_id": event_id,
        "outcome_key": outcome,
        "odds": odds,
    }


@contextmanager
def frozen_service_clock() -> Iterator[None]:
    """``utcnow`` at ``FROZEN_NOW`` where a write takes a time from it: auto-settlement
    stamps ``settled_at`` with it, and the mock sync connection anchors its bets' times on
    it. A fixture time must never come from the wall clock."""
    from oddvex_api.bets import service
    from oddvex_api.sync import router as sync_router

    originals = (service.utcnow, sync_router.utcnow)
    service.utcnow = sync_router.utcnow = lambda: FROZEN_NOW  # type: ignore[assignment]
    try:
        yield
    finally:
        service.utcnow, sync_router.utcnow = originals  # type: ignore[assignment]


def _sign_in(client: TestClient, email: str) -> dict[str, str]:
    body = {"email": email, "password": PASSWORD, "display_name": "Fixture", "age_confirmed": True}
    response = client.post("/v1/auth/register", json=body)
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@dataclass
class Accounts:
    headers: dict[str, dict[str, str]]
    bets: dict[str, str]
    captured: dict[str, tuple[int, bytes]]


def build_tracker_accounts(
    client: TestClient,
    params: Mapping[str, str] | None = None,
    *,
    sync: bool = True,
    prefix: str = "",
) -> Accounts:
    """The fixture accounts (main, partial and, with ``sync``, sync). ``params`` is added to
    every write (``provenance=true``). ``prefix`` starts every address, so a second set of
    the same accounts can live in the same database (F06's Dollar View set)."""
    query = dict(params or {})
    main = _sign_in(client, f"{prefix}fixture-main@example.test")
    #: The account the writes below are made as.
    signed_in = {"as": main}
    bets: dict[str, str] = {}
    captured: dict[str, tuple[int, bytes]] = {}

    def write(name: str, method: str, path: str, body: Mapping[str, Any] | None) -> dict[str, Any]:
        response = client.request(method, path, json=body, params=query, headers=signed_in["as"])
        assert response.status_code in (200, 201), (name, response.status_code, response.text)
        captured[name] = (response.status_code, response.content)
        return response.json()  # type: ignore[no-any-return]

    def create(key: str, minutes: int, legs: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        bet_type = extra.pop("bet_type", "straight" if len(legs) == 1 else "parlay")
        body = {
            "bet_type": bet_type,
            "legs": legs,
            "sportsbook": extra.pop("sportsbook", "Kestrel Bets"),
            "placed_at": at(minutes),
            **extra,
        }
        created = write(f"create_{key}", "POST", "/v1/bets", body)
        bets[key] = created["id"]
        return created

    def settle(key: str, minutes: int, **body: Any) -> dict[str, Any]:
        return write(
            f"settle_{key}",
            "POST",
            f"/v1/bets/{bets[key]}/settle",
            {"settled_at": at(minutes), **body},
        )

    # Singles. Bet single_won is one of the two bets with a closing price on every leg.
    create("single_won", 30 * DAY, [_leg(-110, closing_odds=-120)], stake=50)
    settle("single_won", 29 * DAY, result="won")
    create(
        "single_lost",
        28 * DAY,
        [_leg("+150", selection="Away side")],
        stake=20,
        sportsbook="Northline",
    )
    settle("single_lost", 27 * DAY - 7, result="lost")
    create("single_push", 26 * DAY, [_leg(-105, market="spread", line=-3.0)], stake=15.5)
    settle("single_push", 25 * DAY - 11, result="push")
    create(
        "single_void",
        24 * DAY,
        [_leg(2.35, odds_format="decimal")],
        stake=12.25,
        sportsbook="Summit",
    )
    settle("single_void", 23 * DAY - 13, result="void")
    create("single_half", 22 * DAY, [_leg(-115, market="total", line=221.25)], stake=40)
    settle("single_half", 21 * DAY - 17, result="half_won")
    create(
        "cashout", 20 * DAY, [_leg("+210", closing_odds="+190")], stake=30, sportsbook="Northline"
    )
    settle("cashout", 19 * DAY - 19, result="cashout", cashout_amount=31.4)

    # A parlay priced from its legs (a push and a void leg), with a closing price on every
    # leg: the second bet with one.
    parlay = create(
        "parlay_legs",
        18 * DAY,
        [
            _leg(-110, closing_odds=-120),
            _leg("+150", closing_odds="+140"),
            _leg(-200, closing_odds=-210),
        ],
        stake=50,
    )
    settle(
        "parlay_legs",
        17 * DAY - 23,
        leg_results=[
            {"leg_id": parlay["legs"][0]["id"], "result": "won"},
            {"leg_id": parlay["legs"][1]["id"], "result": "push"},
            {"leg_id": parlay["legs"][2]["id"], "result": "void"},
        ],
    )
    # A parlay with its own price; one leg carries a closing price.
    create(
        "parlay_override",
        16 * DAY,
        [_leg(-110, closing_odds=-115), _leg(120)],
        stake=10,
        odds="+600",
        bet_type="sgp",
    )
    settle("parlay_override", 15 * DAY - 29, result="won")
    # The largest stored settle: payout 999999990000.00, near the money column's limit.
    create("maximum", 14 * DAY, [_leg(1000000, odds_format="decimal")], stake=999999.99)
    settle("maximum", 13 * DAY - 31, result="won")
    # A pending bet with 20 legs, then edited.
    create(
        "twenty_legs",
        12 * DAY,
        [_leg(-110 - i, selection=f"Leg {i + 1}") for i in range(20)],
        stake=1,
    )
    write(
        "update_twenty_legs",
        "PATCH",
        f"/v1/bets/{bets['twenty_legs']}",
        {"stake": 2.5, "notes": "edited"},
    )
    # Structured legs: one on a final event (auto-settled), one on an upcoming event.
    create("auto_final", 10 * DAY, [_structured(EVENT_FINAL, "home", -130)], stake=25)
    create("auto_upcoming", 9 * DAY, [_structured(EVENT_UPCOMING, "away", 115)], stake=25)
    create("pending_plain", 60, [_leg("+300")], stake=5, sportsbook="Oldmill")
    with frozen_service_clock():
        write("auto_settle", "POST", "/v1/bets/auto-settle", None)

    # A parlay priced from its legs, settled lost from one lost leg while its other leg has
    # no result yet. Its own account, so the main account's bodies stay as recorded.
    signed_in["as"] = partial_headers = _sign_in(client, f"{prefix}fixture-partial@example.test")
    partial = create(
        "parlay_partial", 8 * DAY, [_leg(-110), _leg("+150", selection="Second leg")], stake=10
    )
    settle(
        "parlay_partial",
        7 * DAY - 37,
        leg_results=[{"leg_id": partial["legs"][0]["id"], "result": "lost"}],
    )

    headers = {"main": main, "partial": partial_headers}
    if sync:
        sync_headers = _sign_in(client, f"{prefix}fixture-sync@example.test")
        with frozen_service_clock():
            connection = client.post(
                "/v1/sync/connections",
                json={"provider": "mock"},
                params=query,
                headers=sync_headers,
            )
        assert connection.status_code == 201, connection.text
        ran = client.post(
            f"/v1/sync/connections/{connection.json()['id']}/sync",
            params=query,
            headers=sync_headers,
        )
        assert ran.status_code == 200, ran.text
        headers["sync"] = sync_headers
    return Accounts(headers=headers, bets=bets, captured=captured)


# --------------------------------------------------------------- running cases
_HEX_ID = re.compile(r"^[0-9a-f]{32}$")
_ID_KEYS = {"id", "bet_id", "sync_connection_id"}
_TIME_KEYS = {"created_at", "updated_at"}


def normalize(document: Any) -> Any:
    """Generated ids, ``created_at`` and ``updated_at`` replaced by placeholders."""
    if isinstance(document, dict):
        out = {}
        for key, value in document.items():
            if key in _ID_KEYS and isinstance(value, str) and _HEX_ID.match(value):
                out[key] = "<id>"
            elif key in _TIME_KEYS and isinstance(value, str):
                out[key] = "<time>"
            else:
                out[key] = normalize(value)
        return out
    if isinstance(document, list):
        return [normalize(item) for item in document]
    return document


def canonical(case: Case, content: bytes) -> bytes:
    """What is compared: the body itself, or for a tracker case the body with its
    placeholders, re-encoded compactly (the encoding FastAPI uses)."""
    if not case.tracker:
        return content
    return json.dumps(
        normalize(json.loads(content)), ensure_ascii=False, separators=(",", ":")
    ).encode()


def run_case(
    case: Case,
    client: TestClient,
    accounts: Accounts | None,
    extra: Mapping[str, str] | None = None,
) -> tuple[int, bytes]:
    if case.captured is not None:
        assert accounts is not None
        return accounts.captured[case.captured]
    headers = accounts.headers[case.account] if accounts is not None and case.account else {}
    path = case.path.format(**(accounts.bets if accounts is not None else {}))
    response = client.request(
        case.method, path, params={**case.params, **(extra or {})}, json=case.body, headers=headers
    )
    return response.status_code, response.content


def run_cases(
    clients: Callable[[str], TestClient],
    cases: list[Case],
    extra: Mapping[str, str] | None = None,
    accounts: Accounts | None = None,
) -> dict[str, tuple[int, bytes]]:
    """Every case, on the client for its clock. Tracker accounts are built on the frozen
    client first (with ``extra`` on the writes) unless given."""
    if accounts is None and any(case.tracker for case in cases):
        accounts = build_tracker_accounts(clients("frozen"), extra)
    return {case.name: run_case(case, clients(case.clock), accounts, extra) for case in cases}


def baseline_path(case: Case) -> Path:
    return BASELINE_DIR / f"{case.name}.json"


#: The SQL each default read of ``BASELINE_CASES`` ran before this item, on SQLite.
STATEMENTS_PATH = BASELINE_DIR.parent / "baseline_statements.json"


def default_statements(
    clients: Callable[[str], TestClient], accounts: Accounts
) -> dict[str, tuple[int, list[str]]]:
    """For each case that makes its own request: its status and the SQL text it ran, in
    order, whitespace collapsed (the bound values are not part of the text)."""
    from sqlalchemy import event

    seen: dict[str, tuple[int, list[str]]] = {}
    for case in BASELINE_CASES:
        if case.captured is not None:
            continue
        client = clients(case.clock)
        statements: list[str] = []

        def record(
            conn: Any, cursor: Any, statement: str, *args: Any, into: list[str] = statements
        ) -> None:
            into.append(" ".join(statement.split()))

        engine = client.app.state.engine  # type: ignore[attr-defined]
        event.listen(engine, "before_cursor_execute", record)
        try:
            status, _ = run_case(case, client, accounts)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        seen[case.name] = (status, statements)
    return seen


@contextmanager
def case_clients(
    make_app: Callable[..., Any], **settings: Any
) -> Iterator[Callable[[str], TestClient]]:
    """A client per clock, on apps built by ``make_app`` (the test fixture, or the pin
    script's own) with the synthetic provider at that clock. Both apps share the database
    only when ``make_app`` gives them one; the tracker cases use the frozen app alone."""
    from oddvex_api.providers import SyntheticProvider

    open_clients: dict[str, TestClient] = {}
    clocks = {"frozen": FROZEN_NOW, "later": LATER_NOW}

    def client_for(clock: str) -> TestClient:
        if clock not in open_clients:
            moment = clocks[clock]
            provider = SyntheticProvider(seed=SEED, clock=lambda: moment)
            client = TestClient(make_app(provider=provider, **settings))
            client.__enter__()
            open_clients[clock] = client
        return open_clients[clock]

    try:
        yield client_for
    finally:
        for client in open_clients.values():
            client.__exit__(None, None, None)


# ------------------------------------------------------ provenance responses
def set_flag_on(client: TestClient, key: str = "calculation_provenance") -> None:
    from oddvex_api.flags.service import set_flag

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, key, True)
        db.commit()


@contextmanager
def flagged_clients(
    make_app: Callable[..., Any], **settings: Any
) -> Iterator[Callable[[str], TestClient]]:
    """:func:`case_clients` with ``calculation_provenance`` and the ``ITEM_FLAGS`` on in
    every app."""
    flagged: set[str] = set()
    with case_clients(make_app, **settings) as factory:

        def client_for(clock: str) -> TestClient:
            client = factory(clock)
            if clock not in flagged:
                set_flag_on(client)
                for key in ITEM_FLAGS:
                    set_flag_on(client, key)
                flagged.add(clock)
            return client

        yield client_for


@dataclass
class Carrier:
    """One object of a response that carries a ``provenance`` member."""

    case: str
    #: The schema name of the object (``EventOddsOut``).
    model: str
    #: Where the object sits in the response (``[3].event``), for messages.
    where: str
    #: The object as JSON, without its ``provenance`` member.
    body: dict[str, Any]
    provenance: dict[str, Any]


def schema_name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def refs_of(node: Any) -> list[str]:
    """Components a schema node names directly (through unions and arrays)."""
    found: list[str] = []
    if isinstance(node, dict):
        if "$ref" in node:
            found.append(schema_name(node["$ref"]))
        for key in ("anyOf", "oneOf", "allOf"):
            for item in node.get(key, []):
                found.extend(refs_of(item))
        if "items" in node:
            found.extend(refs_of(node["items"]))
    return found


def response_schema(doc: dict[str, Any], operation: str) -> dict[str, Any]:
    for item in doc["paths"].values():
        for op in item.values():
            if isinstance(op, dict) and op.get("operationId") == operation:
                for code, response in op["responses"].items():
                    if code.startswith("2") and "content" in response:
                        return response["content"]["application/json"]["schema"]  # type: ignore[no-any-return]
    raise KeyError(operation)


def carriers_of(doc: dict[str, Any], case: str, operation: str, body: Any) -> list[Carrier]:
    """Every carrier in ``body``, typed by walking it against the operation's schema."""
    schemas = doc["components"]["schemas"]
    found: list[Carrier] = []

    def walk(value: Any, node: dict[str, Any], where: str) -> None:
        if value is None:
            return
        if isinstance(value, list):
            items = node.get("items")
            if items is None:
                for option in node.get("anyOf", []):
                    if option.get("type") == "array":
                        items = option["items"]
            for index, item in enumerate(value):
                walk(item, items or {}, f"{where}[{index}]")
            return
        if not isinstance(value, dict):
            return
        names = refs_of(node)
        if not names:
            return
        name = names[0]
        schema = schemas[name]
        if "provenance" in schema.get("properties", {}):
            body = {k: v for k, v in value.items() if k != "provenance"}
            assert "provenance" in value, f"{case} {where}: {name} has no provenance member"
            found.append(Carrier(case, name, where, body, value["provenance"]))
        for prop_name, prop in schema.get("properties", {}).items():
            if prop_name != "provenance" and prop_name in value:
                walk(value[prop_name], prop, f"{where}.{prop_name}")

    walk(body, response_schema(doc, operation), "")
    return found


def leaves(doc: dict[str, Any], carrier: Carrier) -> list[tuple[str, dict[str, Any] | None]]:
    """The numeric and subject leaves of a carrier, read from its body and the published
    schema (never from its provenance): ``(path with [*], number declaration)``; the
    declaration is ``None`` for a subject. Exempt numbers are left out; nested carriers
    are not entered."""
    schemas = doc["components"]["schemas"]
    found: dict[str, dict[str, Any] | None] = {}

    def walk(value: Any, name: str, prefix: str) -> None:
        schema = schemas[name]
        subject = schema.get("x-oddvex-subject") or []
        for path in subject:
            found.setdefault(prefix + path, None)
        for prop_name, prop in schema.get("properties", {}).items():
            if prop_name == "provenance" or prop_name not in value:
                continue
            spec = prop.get("x-oddvex-number")
            child = value[prop_name]
            names = refs_of(prop)
            listed = isinstance(child, list)
            path = prefix + prop_name + ("[*]" if listed else "")
            if spec is not None:
                if spec["kind"] in ("derived", "quoted", "entered", "setting"):
                    found[path] = spec
                continue
            if not names or names[0] == "PriceOut":
                continue
            target = schemas[names[0]]
            if "provenance" in target.get("properties", {}):
                continue
            items = child if listed else [child]
            for item in items:
                if isinstance(item, dict):
                    walk(item, names[0], path + ".")

    walk(carrier.body, carrier.model, "")
    return list(found.items())


def failing_paths(doc: dict[str, Any], carrier: Carrier) -> set[str]:
    """What the "Done when" checks find wrong with one carrier: the paths that have no
    provenance or do not reproduce from it, and ``"<structure>"`` for a malformed object
    (an unused call or input, a link to a call that is not stored, an unregistered
    version, a marker on a field that is not stored). Empty for a valid carrier."""
    from oddvex_api.provenance import registry
    from oddvex_api.provenance.replay import CannotReproduce, extract, plain, reproduce, same

    prov = json.loads(json.dumps(carrier.provenance))
    found: set[str] = set()
    declared = dict(leaves(doc, carrier))
    for path, spec in declared.items():
        field = prov["fields"].get(path)
        if field is None:
            found.add(path)
        elif "unrecorded" in field and not (spec or {}).get("stored"):
            found.add("<structure>")
    calls = prov["calls"]
    used = {f["call"] for f in prov["fields"].values() if "call" in f}
    for index, call in enumerate(calls):
        for source, _ in (call.get("links") or {}).values():
            used.add(source)
            try:
                stored = registry.get(calls[source]["method"], calls[source]["version"]).stored
            except (registry.UnknownMethod, IndexError):
                stored = False
            if not stored or source >= index:
                found.add("<structure>")
    if used != set(range(len(calls))):
        found.add("<structure>")
    if {name for call in calls for name in call["inputs"]} != set(prov["inputs"]):
        found.add("<structure>")
    try:
        expected = reproduce(
            {**prov, "fields": {p: f for p, f in prov["fields"].items() if "call" in f}}
        )
    except (registry.UnknownMethod, CannotReproduce, LookupError, TypeError, ValueError):
        return found | {"<structure>"}
    body = plain(carrier.body)
    for path, value in expected.items():
        if not same(value, extract(body, path)):
            found.add(path)
    return found


# ------------------------------------------------------------- F03 account
#: Capture times of the ``leak`` account's archive (2026-03-14, UTC). The synthetic NBA game
#: ``evt_nba_20260314_3`` starts at 18:00 and the NFL game ``evt_nfl_20260314_3`` at 19:00,
#: so each has a last pregame capture within 840 s of its start and a capture after it.
LEAK_CAPTURES = ("17:30", "17:36", "17:42", "17:54", "18:02", "18:30", "18:54", "19:02")
_LEAK_BETS = [
    ("evt_nba_20260314_3", "17:31"),
    ("evt_nba_20260314_3", "17:37"),
    ("evt_nba_20260314_3", "17:43"),
    ("evt_nfl_20260314_3", "17:37"),
    ("evt_nfl_20260314_3", "17:43"),
    ("evt_nfl_20260314_3", "18:31"),
]


def build_leak_account(client: TestClient, accounts: Accounts) -> None:
    """Account ``leak`` for the F03 cases: the archive captured with the synthetic schedule
    (no overrides) at :data:`LEAK_CAPTURES`, twelve straight moneyline bets of $10 at
    Northline or Summit (home and away of each game and time, prices 1.50 and 9.00 in
    turn, settled won or lost), one spread bet at a quoted line (``leak_bet``, the
    placement-prices case) and one parlay. Built only for ``ITEM_CASES``."""
    from decimal import Decimal

    from oddvex_api.archive.capture import capture_pass
    from oddvex_api.db import Bet, BetLeg, User, new_id
    from oddvex_api.providers import SyntheticProvider

    app = client.app
    set_flag_on(client, "snapshot_archive")
    for text in LEAK_CAPTURES:
        hour, minute = (int(part) for part in text.split(":"))
        moment = FROZEN_NOW.replace(hour=hour, minute=minute)
        provider = SyntheticProvider(seed=SEED, clock=lambda moment=moment: moment)
        report = capture_pass(app.state.engine, provider, app.state.settings, force=True)  # type: ignore[attr-defined]
        assert report.odds is not None and report.odds.status == "ok", report
    accounts.headers["leak"] = _sign_in(client, "fixture-leak@example.test")
    serial = 0
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.query(User).filter(User.email == "fixture-leak@example.test").one()
        for event_id, text in _LEAK_BETS:
            hour, minute = (int(part) for part in text.split(":"))
            for side in ("home", "away"):
                price = Decimal("1.500000") if serial % 2 == 0 else Decimal("9.000000")
                won = serial % 3 != 2
                book = "northline" if serial % 4 < 2 else "summit"
                bet = Bet(
                    id=new_id(),
                    user_id=user.id,
                    bet_type="straight",
                    status="settled",
                    result="won" if won else "lost",
                    sportsbook=book.title(),
                    sportsbook_key=book,
                    stake=Decimal("10.00"),
                    odds_decimal=price,
                    profit=(Decimal("10.00") * (price - 1)) if won else Decimal("-10.00"),
                    placed_at=FROZEN_NOW.replace(hour=hour, minute=minute, second=serial),
                    settled_at=FROZEN_NOW.replace(hour=19, minute=20, second=serial),
                )
                bet.legs.append(
                    BetLeg(
                        position=0,
                        selection=f"Fixture {side}",
                        event_label="Fixture event",
                        market="moneyline",
                        event_id=event_id,
                        outcome_key=side,
                        odds_decimal=price,
                    )
                )
                db.add(bet)
                serial += 1
        # One spread bet at the home team's quoted line, so every line of the
        # placement-prices answer (the leg's, best overall, best at your books) is shown.
        event_id, text = _LEAK_BETS[0]
        hour, minute = (int(part) for part in text.split(":"))
        placed = FROZEN_NOW.replace(hour=hour, minute=minute, second=59)
        captured = FROZEN_NOW.replace(hour=17, minute=30)  # the capture covering it
        reader = SyntheticProvider(seed=SEED, clock=lambda: captured)
        line = next(
            outcome.line
            for snapshot in reader.get_odds(event_id, "spread")
            if snapshot.sportsbook_id == "northline"
            for outcome in snapshot.outcomes
            if outcome.key == "home" and outcome.line is not None
        )
        spread = Bet(
            id=new_id(),
            user_id=user.id,
            bet_type="straight",
            status="settled",
            result="won",
            sportsbook="Northline",
            sportsbook_key="northline",
            stake=Decimal("10.00"),
            odds_decimal=Decimal("1.900000"),
            profit=Decimal("9.00"),
            placed_at=placed,
            settled_at=FROZEN_NOW.replace(hour=19, minute=22),
        )
        spread.legs.append(
            BetLeg(
                position=0,
                selection="Fixture home spread",
                event_label="Fixture event",
                market="spread",
                event_id=event_id,
                outcome_key="home",
                line=Decimal(str(line)),
                odds_decimal=Decimal("1.900000"),
            )
        )
        db.add(spread)
        accounts.bets["leak_bet"] = spread.id
        parlay = Bet(
            id=new_id(),
            user_id=user.id,
            bet_type="parlay",
            status="settled",
            result="lost",
            sportsbook="Northline",
            sportsbook_key="northline",
            stake=Decimal("10.00"),
            odds_decimal=Decimal("3.000000"),
            profit=Decimal("-10.00"),
            placed_at=FROZEN_NOW.replace(hour=17, minute=40),
            settled_at=FROZEN_NOW.replace(hour=19, minute=21),
        )
        for position, (event_id, _) in enumerate(_LEAK_BETS[::3]):
            parlay.legs.append(
                BetLeg(
                    position=position,
                    selection="Fixture home",
                    event_label="Fixture event",
                    market="moneyline",
                    event_id=event_id,
                    outcome_key="home",
                    odds_decimal=Decimal("1.732051"),
                )
            )
        db.add(parlay)
        db.commit()


def build_item_accounts(client: TestClient, accounts: Accounts) -> None:
    """The accounts the ``ITEM_CASES`` sign in as, added to ``accounts``."""
    build_leak_account(client, accounts)
