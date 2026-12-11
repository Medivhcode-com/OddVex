"""F04 Today: a home screen of at most ten cards built by fixed rules.

The three "Done when" lines of the backlog item are the first three tests:

* card order is deterministic for a fixture user;
* the empty state renders;
* every card passes through the suppression hook.

Everything is synthetic (``today_support``); the request clock is the provider's frozen
``now()``; nothing sleeps.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from oddvex_api.bets.service import auto_settle, grade_pending
from oddvex_api.db import Bet, BetLeg, User
from oddvex_api.provenance.records import NO_RECORD
from oddvex_api.providers.base import LineSeries, OddsSnapshot, PropOffer
from oddvex_api.suppression.verdict import HEADER

from .conftest import auth_headers
from .suppression_support import MODES, SOURCE, enable_hook, end_quiet, make_quiet, set_flag
from .today_support import (
    BET,
    E1,
    E2,
    E3,
    E4,
    EXPECTED_IDS,
    EXPECTED_MORE,
    MONDAY,
    PLAYER,
    RESEARCH,
    RULE,
    TOTAL_GAME,
    WON_HOME,
    T,
    TodayWorld,
    build_dana,
    clear_dana,
    hexid,
    user_id_of,
)

Headers = dict[str, str]
NOTHING = "Nothing needs your attention right now."
#: The two market kinds, written out here: the test does not read the registry it checks.
MARKET_KINDS = {"alert_reached", "last_research"}
ALL_KINDS = {"settlement", "open_bets", "stake_reminder", "watchlist_game"} | MARKET_KINDS


class TodayNoMarket(TodayWorld):
    """The oracle: the same world with no market at all."""

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        return []

    def get_line_history(self, event_id: str, market: str) -> list[LineSeries]:
        return []

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        return []


@pytest.fixture
def world() -> TodayWorld:
    return TodayWorld()


@pytest.fixture
def app(make_app: Any, world: TodayWorld) -> FastAPI:
    built = make_app(provider=world)
    return built


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        set_flag(app, "today", True)
        yield test_client


@pytest.fixture
def dana(app: FastAPI, client: TestClient) -> tuple[Headers, str]:
    headers = auth_headers(client, "dana@example.test")
    user_id = user_id_of(client, headers)
    build_dana(app, user_id)
    return headers, user_id


def today(client: TestClient, headers: Headers | None, research: str | None = None) -> Any:
    params = {"research": research} if research is not None else None
    return client.get("/v1/me/today", headers=headers or {}, params=params)


def ids(body: dict[str, Any]) -> list[str]:
    return [card["id"] for card in body["cards"]]


def statements_during(app: FastAPI, action: Any) -> tuple[Any, list[str]]:
    recorded: list[str] = []

    def record(*args: Any) -> None:
        recorded.append(str(args[2]))

    event.listen(app.state.engine, "before_cursor_execute", record)
    try:
        result = action()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", record)
    return result, recorded


# ------------------------------------------------------------- "Done when" lines
def test_card_order_is_deterministic_for_the_fixture_user(
    app: FastAPI, client: TestClient, world: TodayWorld, dana: tuple[Headers, str]
) -> None:
    """Every rule that orders by time has a tie in the fixture (B1/B7, E2/E3, R1/R2) and
    every cap is filled, so a missing id tie-break, a wrong sort key, cap or rule order,
    or reliance on insertion or provider order changes the list or the rebuilt answer."""
    headers, user_id = dana
    first = today(client, headers, RESEARCH)
    assert first.status_code == 200, first.text
    body = first.json()
    assert ids(body) == EXPECTED_IDS
    assert body["more"] == EXPECTED_MORE
    assert len(body["cards"]) == 10
    assert body["needs_attention"] is True and body["message"] is None
    assert body["rules"] == "today@1" and body["as_of"] == "2026-03-14T19:30:00Z"
    # Two consecutive requests are byte for byte equal.
    assert today(client, headers, RESEARCH).content == first.content
    # The same rows written again in reverse order, with the provider listing its events
    # in reverse: the same answer, byte for byte.
    clear_dana(app, user_id)
    assert ids(today(client, headers, RESEARCH).json()) == [f"last_research:player:{PLAYER}"]
    build_dana(app, user_id, reverse=True)
    world.reverse = True
    app.state.cache.clear()
    assert today(client, headers, RESEARCH).content == first.content


def test_empty_state_for_a_user_with_nothing_to_look_at(client: TestClient) -> None:
    erin = auth_headers(client, "erin@example.test")
    response = today(client, erin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cards"] == []
    assert body["needs_attention"] is False
    assert body["message"] == NOTHING
    assert body["more"] == {"settlements": 0, "watchlist": 0, "alerts": 0}


@pytest.mark.parametrize("mode", MODES)
def test_every_card_passes_through_the_suppression_hook(
    app: FastAPI,
    client: TestClient,
    world: TodayWorld,
    dana: tuple[Headers, str],
    mode: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hook runs once, before any rule, with dana's id and the request clock. While
    she is suppressed the market rules do not run (no card, no count), and every other
    card is the one a provider with no market at all gives: her own records as usual,
    watched games without prices. The suppressed answer is checked against a literal."""
    from oddvex_api.suppression import hook
    from oddvex_api.today import rules

    headers, user_id = dana
    enable_hook(app)
    plain = today(client, headers, RESEARCH).json()
    assert {card["kind"] for card in plain["cards"]} == ALL_KINDS
    make_quiet(app, user_id, mode, T)

    calls: list[tuple[Any, ...]] = []
    real_check = hook.check

    def spy(db: Any, viewer: str | None, now: Any) -> Any:
        calls.append(("hook", viewer, now))
        return real_check(db, viewer, now)

    def logged(rule: Any) -> Any:
        def build(ctx: Any, cap: int) -> Any:
            calls.append(("rule", rule.kind))
            return rule.build(ctx, cap)

        return rule._replace(build=build)

    monkeypatch.setattr(hook, "check", spy)
    monkeypatch.setattr(rules, "RULES", tuple(logged(rule) for rule in rules.RULES))
    response = today(client, headers, RESEARCH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls[0] == ("hook", user_id, T)
    assert [c for c in calls if c[0] == "hook"] == [calls[0]]
    ran = [c[1] for c in calls if c[0] == "rule"]

    if mode == "none":
        assert HEADER not in response.headers
        assert body == plain
        assert ran == [rule.kind for rule in rules.RULES]
        return

    assert response.headers.get(HEADER) == SOURCE[mode]
    assert ran == ["settlement", "open_bets", "stake_reminder", "watchlist_game"]
    assert ids(body) == [
        f"settlement:{BET['B7']}",
        f"settlement:{BET['B1']}",
        f"settlement:{BET['B2']}",
        "open_bets",
        f"stake_reminder:{MONDAY}",
        f"watchlist_game:{E1}",
        f"watchlist_game:{min(E2, E3)}",
    ]
    assert body["more"] == {"settlements": 2, "watchlist": 1, "alerts": 0}
    assert body["needs_attention"] is True and body["message"] is None
    assert body["refresh"] == plain["refresh"] and body["as_of"] == plain["as_of"]
    # Every card the same as unsuppressed, except that a watched game has no price...
    unsuppressed = {card["id"]: card for card in plain["cards"]}
    for card in body["cards"]:
        if card["kind"] == "watchlist_game":
            assert card["event"]["best_moneyline"] is None
            assert unsuppressed[card["id"]]["event"]["best_moneyline"] is not None
            assert {**card, "event": None} == {**unsuppressed[card["id"]], "event": None}
        else:
            assert card == unsuppressed[card["id"]]
    # ...and the whole answer is the no-market answer with the market cards left out.
    monkeypatch.setattr(rules, "RULES", rules.RULES)
    no_market = TodayNoMarket()
    app.state.provider = no_market
    app.state.cache.clear()
    try:
        end_quiet(app, user_id, T)
        oracle = today(client, headers, RESEARCH).json()
    finally:
        app.state.provider = world
        app.state.cache.clear()
    assert body["cards"] == [c for c in oracle["cards"] if c["kind"] not in MARKET_KINDS]


# ------------------------------------------------------------ the rule gate itself
def test_every_card_kind_is_pinned_and_classified() -> None:
    """Moving a kind between the two maps is a visible change to this literal."""
    from typing import get_args

    from oddvex_api.suppression.registry import MARKET_CARD_KINDS, OTHER_CARD_KINDS
    from oddvex_api.today import rules, schemas

    classified = {
        **dict.fromkeys(MARKET_CARD_KINDS, "market"),
        **dict.fromkeys(OTHER_CARD_KINDS, "other"),
    }
    assert not set(MARKET_CARD_KINDS) & set(OTHER_CARD_KINDS)
    assert classified == {
        "settlement": "other",
        "open_bets": "other",
        "stake_reminder": "other",
        "watchlist_game": "other",
        "alert_reached": "market",
        "last_research": "market",
    }
    union = get_args(get_args(schemas.TodayCard)[0])
    literals = {model.model_fields["kind"].default for model in union}
    assert literals == set(classified) == {rule.kind for rule in rules.RULES}
    assert [rule.kind for rule in rules.RULES] == [
        "settlement",
        "open_bets",
        "stake_reminder",
        "watchlist_game",
        "alert_reached",
        "last_research",
    ]
    assert [rule.cap for rule in rules.RULES] == [3, 1, 1, 2, 2, 1]
    assert sum(rule.cap for rule in rules.RULES) == rules.MAX_CARDS == 10
    assert all(
        reason.strip() for reason in (*MARKET_CARD_KINDS.values(), *OTHER_CARD_KINDS.values())
    )


def test_an_unclassified_rule_fails_closed(
    app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from oddvex_api.suppression.verdict import NOT_SUPPRESSED, Verdict
    from oddvex_api.today import rules

    made: list[str] = []

    def build(ctx: Any, cap: int) -> tuple[list[Any], int]:
        made.append("built")
        return [], 0

    monkeypatch.setattr(rules, "RULES", (*rules.RULES, rules.Rule("new_kind", 0, build)))
    for verdict in (NOT_SUPPRESSED, Verdict(True, "user")):
        with pytest.raises(KeyError, match="new_kind"):
            rules.run(None, verdict)  # type: ignore[arg-type]
    assert made == []
    # Over HTTP the request fails rather than showing an unclassified card.
    erin = auth_headers(client, "erin@example.test")
    failing = TestClient(app, raise_server_exceptions=False)
    assert failing.get("/v1/me/today", headers=erin).status_code == 500


def test_alert_reasons_are_the_market_rule_kinds() -> None:
    from typing import get_args

    from oddvex_api.suppression.registry import MARKET_RULE_KINDS
    from oddvex_api.today.schemas import AlertReason

    assert set(get_args(AlertReason)) == set(MARKET_RULE_KINDS)


# --------------------------------------------------------------- flag and plans
def test_flag_off_answers_404_before_anything_else(
    app: FastAPI, client: TestClient, dana: tuple[Headers, str]
) -> None:
    headers, _ = dana
    set_flag(app, "today", False)
    for who in (headers, None):
        response, sql = statements_during(app, lambda who=who: today(client, who))
        assert response.status_code == 404, response.text
        assert response.json()["error"]["code"] == "feature_disabled"
        assert response.json()["error"]["details"] == {"flag": "today"}
        assert HEADER not in response.headers
        assert len(sql) == 1 and "feature_flags" in sql[0], sql
    set_flag(app, "today", True)
    assert today(client, None).status_code == 401


def test_with_the_flag_on_a_token_is_required_and_a_suspended_account_is_refused(
    app: FastAPI, client: TestClient
) -> None:
    assert today(client, None).json()["error"]["code"] == "not_authenticated"
    sam = auth_headers(client, "sam@example.test")
    with app.state.session_factory() as db:
        user = db.get(User, user_id_of(client, sam))
        assert user is not None
        user.status = "suspended"
        db.commit()
    response = today(client, sam)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "account_suspended"


def test_live_refresh_follows_the_entitlement(app: FastAPI, client: TestClient) -> None:
    free = auth_headers(client, "fern@example.test")
    premium = auth_headers(client, "piet@example.test")
    with app.state.session_factory() as db:
        user = db.get(User, user_id_of(client, premium))
        assert user is not None
        user.plan = "premium"
        db.commit()
    # premium_gating off (the preview): every signed-in account gets it.
    for headers in (free, premium):
        assert today(client, headers).json()["refresh"] == {"live": True, "interval_seconds": 60}
    set_flag(app, "premium_gating", True)
    assert today(client, free).json()["refresh"] == {"live": False, "interval_seconds": None}
    assert today(client, premium).json()["refresh"] == {"live": True, "interval_seconds": 60}
    # The screen and its cards stay free.
    assert today(client, free).status_code == 200


# ------------------------------------------------------------------ the rules
def test_context_cards_alone_still_say_nothing_needs_attention(
    app: FastAPI, client: TestClient
) -> None:
    gus = auth_headers(client, "gus@example.test")
    created = client.post(
        "/v1/bets",
        json={
            "bet_type": "future",
            "legs": [{"selection": "Season champion", "market": "futures", "odds": 800}],
            "stake": 5,
            "sportsbook": "Northline",
            "placed_at": (T - timedelta(days=3)).isoformat(),
        },
        headers=gus,
    )
    assert created.status_code == 201, created.text
    body = today(client, gus, f"event:{E4}").json()
    assert [card["kind"] for card in body["cards"]] == ["open_bets", "last_research"]
    assert body["needs_attention"] is False
    assert body["message"] == NOTHING
    open_bets = body["cards"][0]
    assert (open_bets["count"], open_bets["checked"]) == (1, 1)


def test_a_bet_on_a_game_not_yet_played_is_not_still_open(
    app: FastAPI, client: TestClient, world: TodayWorld, dana: tuple[Headers, str]
) -> None:
    """B8, a player-prop leg on E4 placed 30 hours ago, cannot be graded; while E4 is to
    be played it makes no card. Once E4 is final it is "still open"."""
    headers, _ = dana

    def b8() -> list[dict[str, Any]]:
        app.state.cache.clear()
        body = today(client, headers).json()
        assert body["more"]["settlements"] >= 2
        return [c for c in body["cards"] if c["id"] == f"settlement:{BET['B8']}"]

    def reasons() -> dict[str, str]:
        with app.state.session_factory() as db:
            from oddvex_api.today.rules import settlement_reason

            bets = db.scalars(select(Bet).where(Bet.id.in_([BET["B8"], BET["B4"]]))).all()
            return {b.id: str(settlement_reason(b, world, {}, {}, T)) for b in bets}

    assert b8() == []
    assert reasons() == {BET["B8"]: "None", BET["B4"]: "open_over_a_day"}
    world.finish(E4, home=100, away=90)
    assert reasons()[BET["B8"]] == "open_over_a_day"


def test_watched_event_list_window(app: FastAPI, world: TodayWorld) -> None:
    from oddvex_api.board import Board
    from oddvex_api.db import WatchlistItem
    from oddvex_api.watchlist.service import watched_event_list, watched_events

    board = Board(world, app.state.settings, app.state.cache)
    items = [
        WatchlistItem(kind="event", ref_id=ref, label=ref, user_id="u") for ref in (E4, E3, E2, E1)
    ]
    everything = [e.id for e in watched_event_list(board, items)]
    assert everything == [E1, min(E2, E3), max(E2, E3), E4]
    assert [e.id for e in watched_events(board, items)] == everything  # unchanged default
    soon = watched_event_list(board, items, starts_before=T + timedelta(hours=12))
    assert [e.id for e in soon] == [E1, min(E2, E3), max(E2, E3)]
    edge = watched_event_list(board, items, starts_before=T + timedelta(hours=2))
    assert [e.id for e in edge] == [E1, min(E2, E3), max(E2, E3)]
    before = watched_event_list(board, items, starts_before=T + timedelta(hours=1))
    assert [e.id for e in before] == [E1]


def test_card_numbers_are_the_tracker_and_board_numbers(
    client: TestClient, dana: tuple[Headers, str]
) -> None:
    headers, _ = dana
    body = today(client, headers, RESEARCH).json()
    watched = {e["id"]: e for e in client.get("/v1/watchlist/events", headers=headers).json()}
    checked = 0
    for card in body["cards"]:
        if card["kind"] == "settlement":
            own = client.get(f"/v1/bets/{card['bet']['id']}", headers=headers)
            assert card["bet"] == own.json()
            checked += 1
        elif card["kind"] == "watchlist_game":
            assert card["event"] == watched[card["event"]["id"]]
            assert card["event"]["best_moneyline"] is not None
            checked += 1
    assert checked == 5


def test_today_writes_nothing(app: FastAPI, client: TestClient, dana: tuple[Headers, str]) -> None:
    headers, user_id = dana
    response, sql = statements_during(app, lambda: today(client, headers, RESEARCH))
    assert response.status_code == 200
    writes = [
        s for s in sql if s.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE"}
    ]
    assert writes == []
    with app.state.session_factory() as db:
        pending = db.scalar(
            select(func.count())
            .select_from(Bet)
            .where(Bet.user_id == user_id, Bet.status == "pending")
        )
    assert pending == 8


def _structured(
    user_id: str, bet_id: str, event_id: str, market: str, key: str, hours: float
) -> Bet:
    line = Decimal("50.5") if market == "total" else None
    placed = T - timedelta(hours=hours)
    bet = Bet(id=bet_id, user_id=user_id, bet_type="straight", status="pending",
              sportsbook="Northline", stake=Decimal("10.00"), odds_decimal=Decimal("1.909091"),
              odds_source="legs",
              placed_at=placed, created_at=placed, updated_at=placed, source="manual")  # fmt: skip
    bet.legs = [
        BetLeg(id=hexid(bet_id[:6] + "e"), position=0, selection="Synthetic pick", market=market,
               league="nba", event_id=event_id, outcome_key=key, line=line,
               odds_decimal=Decimal("1.909091"))
    ]  # fmt: skip
    return bet


def test_open_bet_scan_is_capped(app: FastAPI, client: TestClient) -> None:
    """201 pending bets: the oldest and the newest are both ready to grade. The rule reads
    the 200 oldest, so the oldest gets a card and the newest is not looked at. Rows are
    inserted newest first, so a read without the order would not reach the oldest."""
    olga = auth_headers(client, "olga@example.test")
    user_id = user_id_of(client, olga)
    oldest = _structured(user_id, hexid("e0"), WON_HOME, "moneyline", "home", 300)
    newest = _structured(user_id, hexid("ef"), TOTAL_GAME, "total", "over", 0.5)
    middle = []
    for n in range(199):
        placed = T - timedelta(hours=1, seconds=n)
        bet = Bet(id=hexid(f"e1{n:04x}"), user_id=user_id, bet_type="straight", status="pending",
                  sportsbook="Northline", stake=Decimal("1.00"), odds_decimal=Decimal("2.000000"),
                  odds_source="legs", placed_at=placed, created_at=placed, updated_at=placed,
                  source="manual")  # fmt: skip
        bet.legs = [BetLeg(id=hexid(f"e2{n:04x}"), position=0, selection="Free text",
                           market="moneyline", odds_decimal=Decimal("2.000000"))]  # fmt: skip
        middle.append(bet)
    with app.state.session_factory() as db:
        for bet in [newest, *middle, oldest]:
            db.add(bet)
            db.flush()
        db.commit()
    body = today(client, olga).json()
    settlements = [c for c in body["cards"] if c["kind"] == "settlement"]
    assert [c["id"] for c in settlements] == [f"settlement:{hexid('e0')}"]
    assert settlements[0]["reason"] == "ready_to_grade"
    assert body["more"]["settlements"] == 0
    open_bets = next(c for c in body["cards"] if c["kind"] == "open_bets")
    assert (open_bets["count"], open_bets["checked"]) == (201, 200)


def test_research_parameter(client: TestClient) -> None:
    erin = auth_headers(client, "erin@example.test")
    event_card = today(client, erin, f"event:{E4}").json()["cards"]
    assert [c["id"] for c in event_card] == [f"last_research:event:{E4}"]
    assert event_card[0]["href"] == f"/app/games/{E4}"
    assert event_card[0]["research"]["kind"] == "event" and " at " in event_card[0]["body"]
    player = today(client, erin, f"player:{PLAYER}").json()["cards"]
    assert player[0]["research"] == {
        "kind": "player",
        "ref_id": PLAYER,
        "label": "Osric Tidewell",
        "league": "nba",
    }
    assert player[0]["body"] == "Osric Tidewell" and player[0]["href"] == f"/app/props/{PLAYER}"
    for value in ("player:plr_nobody", "event:evt_none", "team:team_nba_psl", "player:",
                  "event:a b", "player:p/x", "plain"):  # fmt: skip
        response = today(client, erin, value)
        assert response.status_code == 200, value
        assert response.json()["cards"] == [], value
    assert today(client, erin, "player:" + "x" * 80).status_code == 422


def test_cards_link_only_inside_oddvex(client: TestClient, dana: tuple[Headers, str]) -> None:
    from oddvex_api.today import copy

    headers, _ = dana
    body = today(client, headers, RESEARCH).json()
    pattern = re.compile(
        r"^/app/(tracker|settings|alerts|games/[A-Za-z0-9_.-]+|props/[A-Za-z0-9_.-]+)$"
    )
    assert all(pattern.match(card["href"]) for card in body["cards"]), [
        c["href"] for c in body["cards"]
    ]
    texts = [v for v in vars(copy).values() if isinstance(v, (str, tuple, dict))]
    words = json.dumps(texts, default=str).lower() + json.dumps(body).lower()
    for phrase in ("bet now", "place a bet", "wager", "bonus", "sign up at"):
        assert phrase not in words


def test_review_reason_agrees_with_auto_settle(
    app: FastAPI, client: TestClient, world: TodayWorld, dana: tuple[Headers, str]
) -> None:
    """The settlement rule asks auto-settle's own question. Includes a stored row whose
    payout does not fit the money column: auto-settle reports it as needing the user's
    result, and so does Today."""
    headers, user_id = dana
    omar = auth_headers(client, "omar@example.test")
    omar_id = user_id_of(client, omar)
    huge = _structured(omar_id, hexid("f0"), WON_HOME, "moneyline", "home", 60)
    huge.stake, huge.odds_decimal = Decimal("999999999.00"), Decimal("2000.000000")
    huge.legs[0].odds_decimal = Decimal("2000.000000")
    with app.state.session_factory() as db:
        db.add(huge)
        db.commit()
    three_way = {league.key: league.has_draw for league in world.list_leagues()}
    for uid in (user_id, omar_id):
        with app.state.session_factory() as db:
            _, settled, skipped, _ = auto_settle(db, uid, world, record=NO_RECORD)
            outcome = {bet.id: "ready_to_grade" for bet in settled} | dict(skipped)
            db.rollback()
        with app.state.session_factory() as db:
            pending = db.scalars(select(Bet).where(Bet.user_id == uid, Bet.status == "pending"))
            asked = {
                b.id: grade_pending(b, world, {}, three_way, record=NO_RECORD)[0] for b in pending
            }
        assert asked == outcome
    assert outcome == {hexid("f0"): "manual_result_required"}
    cards = today(client, omar).json()["cards"]
    assert [(c["id"], c.get("reason")) for c in cards if c["kind"] == "settlement"] == [
        (f"settlement:{hexid('f0')}", "manual_result_required")
    ]
    dana_cards = {c["id"]: c.get("reason") for c in today(client, headers).json()["cards"]}
    assert dana_cards[f"settlement:{BET['B7']}"] == "ready_to_grade"
    assert dana_cards[f"settlement:{BET['B2']}"] == "manual_result_required"


def test_alert_window_and_kinds(client: TestClient, dana: tuple[Headers, str]) -> None:
    headers, _ = dana
    alerts = [c for c in today(client, headers).json()["cards"] if c["kind"] == "alert_reached"]
    assert [c["alert"]["id"] for c in alerts] == sorted([RULE["R1"], RULE["R2"]])
    assert {c["reason"] for c in alerts} == {"line_move", "price_at_least"}
    assert all(c["href"].startswith("/app/games/") for c in alerts)


def test_one_request_is_bounded(
    app: FastAPI, client: TestClient, dana: tuple[Headers, str]
) -> None:
    """Measured, for the bounds in docs/features/f04.md: the statements one request runs
    and the size of dana's answer (ten cards)."""
    headers, _ = dana
    response, sql = statements_during(app, lambda: today(client, headers, RESEARCH))
    assert response.status_code == 200
    assert len(sql) <= 16, sql
    assert len(response.content) < 16_000, len(response.content)
