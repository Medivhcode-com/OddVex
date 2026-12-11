"""P0.6: a suppressed user sees no opportunity surface, and a new surface cannot skip the
hook.

The oracle: for every registered surface, the answer a suppressed user gets must equal
the answer the same request gets, unsuppressed, from a provider that has no market at
all (no book prices, no line history, no prop offers). Whatever shape the answer has,
no price, line or edge can be left behind. The same request, unsuppressed, against the
real provider must differ from the oracle, which proves the fixture puts market content
in every probe. Actions that would read a current price or line are refused (409).
Community picks: other members' pending picks are left out.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, get_args

import jwt
import pytest
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, WebSocketRequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import event, func, select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import WebSocketRoute

from oddvex_api.alerts.schemas import AlertKind
from oddvex_api.assistant.engine import PAUSED_ANSWER
from oddvex_api.assistant.schemas import AssistantIntent
from oddvex_api.auth.security import JWT_ALGORITHM, JWT_ISSUER, PasswordHashBusy
from oddvex_api.board import Board
from oddvex_api.cache import InMemoryTTLCache
from oddvex_api.db import AlertRule, AuditLog, CommunityPick
from oddvex_api.deps import get_viewer
from oddvex_api.errors import SUPPRESSION_STATE, ApiError
from oddvex_api.providers import SportsDataProvider
from oddvex_api.providers.base import LineSeries, OddsSnapshot, PropOffer
from oddvex_api.quant import QuantError
from oddvex_api.schemas import PriceOut
from oddvex_api.suppression import registry
from oddvex_api.suppression.registry import EXEMPT_OPERATIONS, SURFACES
from oddvex_api.suppression.verdict import HEADER, Verdict
from oddvex_api.suppression.walkers import price_bearing_operations, surface_routes_without_viewer
from oddvex_api.suppression.withheld import WithheldMarket

from .community_support import (
    COMMUNITY_APP,
    enable,
    fresh,
    insert_graded_picks,
    member,
    upcoming,
)
from .explain_support import explain_on
from .fakes import ControlledProvider, moneyline, spread, total
from .scorecard_support import tiny_series
from .suppression_support import (
    SOURCE,
    SUPPRESSED_MODES,
    enable_hook,
    end_quiet,
    make_quiet,
    set_flag,
)

Headers = dict[str, str]


class NoMarket(ControlledProvider):
    """The oracle: the same world with no market at all."""

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        return []

    def get_line_history(self, event_id: str, market: str) -> list[LineSeries]:
        return []

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        return []


@dataclass(frozen=True)
class Probe:
    name: str
    operation: str
    method: str
    path: str
    body: dict[str, Any] | None = None
    #: oracle: equals the no-market answer. refused: 409 suppressed. hidden: other
    #: members' pending picks left out. gone: 404. unchanged: the user's own records.
    #: today: the no-market answer without its market-kind cards (F04).
    #: scorecard: F12's answer without its summary or records, the rest unchanged.
    kind: str = "oracle"


#: One probe or more per registered surface (the assistant has its own test). Refused
#: probes change state when unsuppressed, so they run last.
PROBES: tuple[Probe, ...] = (
    Probe("events", "list_events", "GET", "/v1/events?league=nba"),
    Probe("event", "get_event", "GET", "/v1/events/{event}"),
    Probe("player", "get_player", "GET", "/v1/players/{player}"),
    Probe("odds_ml", "get_event_odds", "GET", "/v1/events/{event}/odds?market=moneyline"),
    Probe("odds_spread", "get_event_odds", "GET", "/v1/events/{event}/odds?market=spread"),
    Probe("odds_total", "get_event_odds", "GET", "/v1/events/{event}/odds?market=total"),
    Probe(
        "history_ml",
        "get_event_line_history",
        "GET",
        "/v1/events/{event}/line-history?market=moneyline",
    ),
    Probe(
        "history_spread",
        "get_event_line_history",
        "GET",
        "/v1/events/{event}/line-history?market=spread",
    ),
    Probe(
        "history_total",
        "get_event_line_history",
        "GET",
        "/v1/events/{event}/line-history?market=total",
    ),
    Probe("props", "get_player_props", "GET", "/v1/players/{player}/props?market={prop}"),
    Probe("prop_board", "list_props", "GET", "/v1/props?league=nba"),
    Probe("value", "list_value", "GET", "/v1/value"),
    Probe("value_spread", "list_value", "GET", "/v1/value?market=spread"),
    Probe("value_total", "list_value", "GET", "/v1/value?market=total"),
    Probe(
        "scorecard_series",
        "get_scorecard_series",
        "GET",
        "/v1/scorecards/value_flags/series/{series}",
        kind="scorecard",
    ),
    Probe(
        "scorecard_records",
        "list_scorecard_records",
        "GET",
        "/v1/scorecards/value_flags/series/{series}/records",
        kind="scorecard",
    ),
    Probe("watchlist", "list_watchlist", "GET", "/v1/watchlist"),
    Probe(
        "watch_add",
        "add_watchlist_item",
        "POST",
        "/v1/watchlist",
        {"kind": "event", "ref_id": "{event}"},
    ),
    Probe("watch_events", "list_watchlist_events", "GET", "/v1/watchlist/events"),
    Probe("alerts", "list_alerts", "GET", "/v1/alerts"),
    Probe(
        "alert_start",
        "create_alert",
        "POST",
        "/v1/alerts",
        {"kind": "game_start", "event_id": "{event_b}", "minutes_before": 15},
    ),
    Probe("alert_pause", "update_alert", "PATCH", "/v1/alerts/{price_rule}", {"state": "paused"}),
    Probe("today", "get_today", "GET", "/v1/me/today", kind="today"),
    Probe("feed", "get_feed", "GET", "/v1/community/feed?scope=everyone", kind="hidden"),
    Probe("picks", "list_picks", "GET", "/v1/community/picks", kind="hidden"),
    Probe("my_picks", "list_picks", "GET", "/v1/community/picks?handle=ada", kind="unchanged"),
    Probe("their_pick", "get_pick", "GET", "/v1/community/picks/{grace_pick}", kind="gone"),
    Probe("my_pick", "get_pick", "GET", "/v1/community/picks/{ada_pick}", kind="unchanged"),
    Probe(
        "alert_line",
        "create_alert",
        "POST",
        "/v1/alerts",
        {
            "kind": "line_move",
            "event_id": "{event_b}",
            "market": "spread",
            "outcome_key": "home",
            "min_move": 2,
        },
        kind="refused",
    ),
    Probe(
        "alert_rearm",
        "update_alert",
        "PATCH",
        "/v1/alerts/{line_rule}",
        {"state": "active"},
        kind="refused",
    ),
    Probe(
        "pick_post",
        "create_pick",
        "POST",
        "/v1/community/picks",
        {"event_id": "{event}", "market": "moneyline", "outcome_key": "away"},
        kind="refused",
    ),
    Probe(
        "slip_check",
        "check_bet_slip",
        "POST",
        "/v1/check-my-bet",
        {"text": "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)"},
        kind="refused",
    ),
    Probe("leak", "get_leak_report", "GET", "/v1/leak-report", kind="paused"),
    Probe(
        "leak_breakdown",
        "get_leak_report_breakdown",
        "GET",
        "/v1/leak-report/breakdown",
        kind="paused",
    ),
    # F07: an explanation of a figure whose record holds current market data is refused;
    # one whose record holds none (a calculator's) is the same answer either way.
    Probe(
        "explain_market",
        "explain_number",
        "POST",
        "/v1/explain",
        {"$body": "market"},
        kind="refused",
    ),
    Probe(
        "explain_record",
        "explain_number",
        "POST",
        "/v1/explain",
        {"$body": "record"},
        kind="unchanged",
    ),
    # F10: the trend stress member, with its flag on in the scene.
    Probe(
        "props_trend",
        "get_player_props",
        "GET",
        "/v1/players/{player}/props?market={prop}&trend_stress=true",
    ),
)

#: The members of a Leak Report answer that hold figures: all null while paused (F03).
_LEAK_FIGURES = ("books", "bets_count", "cost", "results", "clv", "by_bet_type", "bets")


def test_the_probe_table_covers_every_surface() -> None:
    assert {probe.operation for probe in PROBES} == set(SURFACES) - {"assistant_query"}
    assert len({probe.name for probe in PROBES}) == len(PROBES)


# ----------------------------------------------------------------------- the scene
@dataclass
class Scene:
    app: FastAPI
    client: TestClient
    world: ControlledProvider
    ada: Headers
    ada_id: str
    ids: dict[str, str]
    #: Request bodies built from earlier answers (F07's explain probes): ``{"$body": name}``.
    bodies: dict[str, Any] = field(default_factory=dict)

    def fill(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.format(**self.ids)
        if isinstance(value, dict) and set(value) == {"$body"}:
            return self.bodies[value["$body"]]
        if isinstance(value, dict):
            return {key: self.fill(item) for key, item in value.items()}
        return value

    def call(self, probe: Probe, headers: Headers | None = None) -> Any:
        return self.client.request(
            probe.method,
            self.fill(probe.path),
            json=self.fill(probe.body),
            headers=self.ada if headers is None else headers,
        )

    def oracle(self, probe: Probe) -> Any:
        """The same request, unsuppressed, against the world with no market."""
        no_market = NoMarket(now=self.world.current)
        no_market._finished = dict(self.world._finished)
        no_market._hidden = set(self.world._hidden)
        self.app.state.provider = no_market
        self.app.state.cache.clear()
        try:
            return self.call(probe)
        finally:
            self.app.state.provider = self.world
            self.app.state.cache.clear()


@pytest.fixture
def world() -> ControlledProvider:
    return ControlledProvider()


@pytest.fixture
def app(make_app: Any, world: ControlledProvider) -> FastAPI:
    return make_app(provider=world, alert_eval_min_seconds=0, **COMMUNITY_APP)


@pytest.fixture
def scene(app: FastAPI, world: ControlledProvider) -> Iterator[Scene]:
    with TestClient(app) as client:
        enable(client)
        enable_hook(app)
        set_flag(app, "check_my_bet", True)
        # F03: the Leak Report surface is behind these two flags.
        set_flag(app, "leak_report", True)
        set_flag(app, "snapshot_archive", True)
        set_flag(app, "today", True)
        set_flag(app, "trend_stress", True)  # F10: the props_trend probe
        ada = member(client, "ada")
        grace = member(client, "grace")
        ada_id = str(client.get("/v1/me", headers=ada).json()["id"])
        event_a, event_b = upcoming(world, index=0), upcoming(world, index=1)
        assert {"moneyline", "spread", "total"} <= set(event_a.markets) & set(event_b.markets)
        # Today's watched-game rule covers games starting within 12 hours: event A is one,
        # so the today probe has a watched-game card whose price the oracle must remove.
        assert event_a.start_time <= world.now() + timedelta(hours=12)
        # One price above the others on event B's total, so every value market has a row.
        world.set_odds(
            event_b.id,
            "total",
            [fresh("northline", total(220.5, 130, -150))]
            + [fresh(book, total(220.5)) for book in ("cardinal", "summit", "kestrel")],
        )
        player = next(p for p in world.list_players(team_id=event_a.home_team_id) if p.prop_markets)
        for body in (
            {"kind": "event", "ref_id": event_a.id},
            {"kind": "team", "ref_id": event_a.home_team_id},
        ):
            assert client.post("/v1/watchlist", json=body, headers=ada).status_code == 201
        price_rule = client.post(
            "/v1/alerts",
            json={
                "kind": "price_at_least",
                "event_id": event_a.id,
                "market": "moneyline",
                "outcome_key": "home",
                "threshold": 900,
            },
            headers=ada,
        ).json()["id"]
        line_rule = client.post(
            "/v1/alerts",
            json={
                "kind": "line_move",
                "event_id": event_a.id,
                "market": "spread",
                "outcome_key": "home",
                "min_move": 1,
            },
            headers=ada,
        ).json()["id"]
        with app.state.session_factory() as db:  # a triggered rule, to be re-armed
            rule = db.get(AlertRule, line_rule)
            assert rule is not None
            rule.state, rule.triggered_at = "triggered", world.now()
            db.commit()
        pick_body = {"event_id": event_a.id, "market": "moneyline", "outcome_key": "home"}
        grace_pick = client.post("/v1/community/picks", json=pick_body, headers=grace)
        assert grace_pick.status_code == 201, grace_pick.text
        ada_pick = client.post(
            "/v1/community/picks", json={**pick_body, "event_id": event_b.id}, headers=ada
        )
        assert ada_pick.status_code == 201, ada_pick.text
        insert_graded_picks(client, "grace", "WL", graded_at=world.now() - timedelta(days=1))
        bodies = _explain_bodies(client, ada, event_a.id)
        set_flag(app, "open_scorecards", True)
        with app.state.session_factory() as db:
            series_id = tiny_series(db, world.name)
        yield Scene(
            app=app,
            client=client,
            world=world,
            ada=ada,
            ada_id=ada_id,
            ids={
                "event": event_a.id,
                "event_b": event_b.id,
                "player": player.id,
                "prop": player.prop_markets[0],
                "price_rule": price_rule,
                "line_rule": line_rule,
                "grace_pick": grace_pick.json()["id"],
                "ada_pick": ada_pick.json()["id"],
                "series": str(series_id),
            },
            bodies=bodies,
        )


def _explain_bodies(client: TestClient, headers: Headers, event_id: str) -> dict[str, Any]:
    """F07: the bodies of the explain probes, from answers issued with ``provenance=true``."""
    explain_on(client)
    odds = client.get(
        f"/v1/events/{event_id}/odds",
        params={"market": "moneyline", "provenance": "true"},
        headers=headers,
    ).json()
    calc = client.post(
        "/v1/quant/no-vig", params={"provenance": "true"}, json={"odds": [-110, -105]}
    ).json()
    return {
        "market": {
            "provenance": odds["provenance"],
            "path": "holds[0].hold",
            "shown": odds["holds"][0]["hold"],
        },
        "record": {"provenance": calc["provenance"], "path": "hold", "shown": calc["hold"]},
    }


def _others_pending(body: dict[str, Any], me: str) -> list[dict[str, Any]]:
    return [p for p in body["items"] if p["status"] == "pending" and p["author"]["handle"] != me]


def _counts(app: FastAPI) -> tuple[int, int]:
    with app.state.session_factory() as db:
        return (
            int(db.scalar(select(func.count()).select_from(AlertRule)) or 0),
            int(db.scalar(select(func.count()).select_from(CommunityPick)) or 0),
        )


def _check(scene: Scene, probe: Probe, mode: str) -> list[str]:
    """Every way ``probe`` can be wrong for ``mode``; empty when it is right."""
    problems: list[str] = []

    def fail(message: str) -> None:
        problems.append(f"{probe.name}: {message}")

    make_quiet(scene.app, scene.ada_id, mode, scene.world.now())
    before = _counts(scene.app)
    suppressed = scene.call(probe)
    after = _counts(scene.app)
    end_quiet(scene.app, scene.ada_id, scene.world.now())
    header = suppressed.headers.get(HEADER)
    if probe.kind == "gone":
        if suppressed.status_code != 404:
            fail(f"suppressed status {suppressed.status_code}, expected 404")
    elif header != SOURCE[mode]:
        fail(f"header {header!r}, expected {SOURCE[mode]!r}")

    if probe.kind == "refused":
        if suppressed.status_code != 409 or suppressed.json()["error"]["code"] != "suppressed":
            fail(f"not refused: {suppressed.status_code} {suppressed.text[:200]}")
        if after != before:
            fail("a refused action wrote something")
        real = scene.call(probe)
        if real.status_code not in (200, 201):
            fail(f"unsuppressed status {real.status_code}: {real.text[:200]}")
        return problems

    if suppressed.status_code >= 300 and probe.kind != "gone":
        fail(f"suppressed status {suppressed.status_code}: {suppressed.text[:200]}")
        return problems
    real = scene.call(probe)
    if HEADER in real.headers:
        fail("unsuppressed answer carries the header")
    if real.status_code not in (200, 201):
        fail(f"unsuppressed status {real.status_code}")
        return problems
    if probe.kind == "oracle":
        oracle = scene.oracle(probe)
        if HEADER in oracle.headers:
            fail("oracle answer carries the header")
        if suppressed.json() != oracle.json():
            fail("suppressed answer differs from the no-market answer")
        if real.json() == oracle.json():
            fail("the fixture shows no market content for this probe")
    elif probe.kind == "hidden":
        if _others_pending(suppressed.json(), "ada"):
            fail("another member's pending pick is shown")
        if not _others_pending(real.json(), "ada"):
            fail("the fixture shows no pending pick of another member")
        kept = [p["id"] for p in suppressed.json()["items"]]
        if not kept or not set(kept) <= {p["id"] for p in real.json()["items"]}:
            fail("own and graded picks are not kept")
    elif probe.kind == "paused":
        body = suppressed.json()
        if body.get("suppressed") is not True or not body.get("note"):
            fail("not the paused body")
        if any(body.get(name) is not None for name in _LEAK_FIGURES):
            fail("the paused body holds a figure")
        if real.json().get("suppressed") is not False:
            fail("the unsuppressed answer says suppressed")
    elif probe.kind == "scorecard":
        hidden, shown = suppressed.json(), real.json()
        if "summary" in shown:
            if hidden["summary"] is not None or shown["summary"] is None:
                fail("the summary is shown while suppressed, or missing when not")
            withheld = {**shown, "summary": None}
        else:
            if hidden["records"] or hidden["next_before"] is not None or not shown["records"]:
                fail("records are shown while suppressed, or missing when not")
            withheld = {**shown, "records": [], "next_before": None}
        if hidden != withheld:
            fail("the suppressed answer differs from the answer without its figures")
    elif probe.kind == "unchanged" and suppressed.json() != real.json():
        fail("the user's own record changed")
    elif probe.kind == "today":
        oracle = scene.oracle(probe).json()
        market = set(registry.MARKET_CARD_KINDS)
        kept = [card for card in oracle["cards"] if card["kind"] not in market]
        attention = {"settlement", "stake_reminder", "watchlist_game", "alert_reached"}
        needs = any(card["kind"] in attention for card in kept)
        expected = {
            **oracle,
            "cards": kept,
            "more": {**oracle["more"], "alerts": 0},
            "needs_attention": needs,
            "message": None if needs else "Nothing needs your attention right now.",
        }
        if suppressed.json() != expected:
            fail("suppressed answer differs from the no-market answer without market cards")
        if not any(card["kind"] in market for card in real.json()["cards"]):
            fail("the fixture shows no market card for this probe")
        if not any(card["kind"] == "watchlist_game" for card in suppressed.json()["cards"]):
            fail("the fixture shows no watched game for this probe")
        if real.json() == oracle:
            fail("the fixture shows no market content for this probe")
    return problems


@pytest.mark.parametrize("mode", SUPPRESSED_MODES)
def test_suppressed_user_sees_no_opportunity_surface(scene: Scene, mode: str) -> None:
    problems = [problem for probe in PROBES for problem in _check(scene, probe, mode)]
    assert problems == []


def test_a_suppressed_answer_with_nothing_in_it_still_carries_the_header(
    app: FastAPI, world: ControlledProvider
) -> None:
    with TestClient(app) as client:
        enable(client)
        enable_hook(app)
        zed = member(client, "zed")
        zed_id = str(client.get("/v1/me", headers=zed).json()["id"])
        make_quiet(app, zed_id, "quiet_plan", world.now())
        for path in ("/v1/alerts", "/v1/watchlist", "/v1/watchlist/events", "/v1/community/feed"):
            response = client.get(path, headers=zed)
            assert response.status_code == 200, (path, response.text)
            assert response.headers.get(HEADER) == "plan", path


# --------------------------------------------------- alerts evaluated during a quiet
def _evaluate_everywhere(app: FastAPI, client: TestClient, headers: Headers) -> None:
    """Every entry point that evaluates rules: the worker's script, the evaluate route and
    reading notifications."""
    from .test_suppression_channels import _script

    worker = _script("evaluate_alerts").run(app.state.settings, provider=app.state.provider)
    assert worker["failed"] == 0
    assert client.post("/v1/alerts/evaluate", headers=headers).status_code == 200
    assert client.get("/v1/notifications", headers=headers).status_code == 200


@pytest.mark.parametrize("crossed", [True, False], ids=["crossed", "not-crossed"])
@pytest.mark.parametrize("mode", SUPPRESSED_MODES)
def test_the_alerts_list_does_not_depend_on_the_market_while_suppressed(
    app: FastAPI, world: ControlledProvider, mode: str, crossed: bool
) -> None:
    """A quiet user's price and line-move rules are not evaluated: whether or not the
    market crossed them during the quiet, the alerts list (a surface) answers exactly as
    before the evaluation. Once the quiet ends they fire on the current market."""
    with TestClient(app) as client:
        enable_hook(app)
        ada = member_headers(client)
        ada_id = str(client.get("/v1/me", headers=ada).json()["id"])
        price_event, line_event = upcoming(world, index=0), upcoming(world, index=1)
        world.set_odds(price_event.id, "moneyline", [fresh("northline", moneyline(120, -140))])
        books = ("northline", "cardinal", "summit")
        world.set_odds(line_event.id, "spread", [fresh(b, spread(-3.5)) for b in books])
        for body in (
            {
                "kind": "price_at_least",
                "event_id": price_event.id,
                "market": "moneyline",
                "outcome_key": "home",
                "threshold": 145,
            },
            {
                "kind": "line_move",
                "event_id": line_event.id,
                "market": "spread",
                "outcome_key": "home",
                "min_move": 1,
            },
        ):
            assert client.post("/v1/alerts", json=body, headers=ada).status_code == 201
        make_quiet(app, ada_id, mode, world.now())
        before = client.get("/v1/alerts", headers=ada)
        assert before.headers.get(HEADER) == SOURCE[mode]
        # During the quiet the market crosses both rules, or moves without crossing them.
        price, line = (150, -5.5) if crossed else (125, -3.0)
        world.set_odds(price_event.id, "moneyline", [fresh("northline", moneyline(price, -170))])
        world.set_odds(line_event.id, "spread", [fresh(b, spread(line)) for b in books])
        _evaluate_everywhere(app, client, ada)
        after = client.get("/v1/alerts", headers=ada)
        assert after.headers.get(HEADER) == SOURCE[mode]
        assert after.json() == before.json()
        assert {rule["state"] for rule in after.json()["items"]} == {"active"}
        with app.state.session_factory() as db:
            audited = db.scalars(
                select(AuditLog.action).where(AuditLog.action.like("alert.%"))
            ).all()
        assert audited == ["alert.create", "alert.create"]  # nothing audited for the quiet

        # The quiet ends: the rules read the current market and fire only if it is crossed.
        end_quiet(app, ada_id, world.now())
        _evaluate_everywhere(app, client, ada)
        rules = client.get("/v1/alerts", headers=ada).json()["items"]
        states = {rule["kind"]: rule["state"] for rule in rules}
        items = client.get("/v1/notifications", headers=ada).json()["items"]
        kinds = sorted(item["kind"] for item in items)
        if crossed:
            assert states == {"price_at_least": "triggered", "line_move": "triggered"}
            assert kinds == ["line_move", "price_alert"]
        else:
            assert states == {"price_at_least": "active", "line_move": "active"}
            assert kinds == []


def test_alert_rule_kinds_are_classified() -> None:
    market, other = set(registry.MARKET_RULE_KINDS), set(registry.OTHER_RULE_KINDS)
    assert market | other == set(get_args(AlertKind)) and not market & other
    assert all(
        reason.strip()
        for reason in {**registry.MARKET_RULE_KINDS, **registry.OTHER_RULE_KINDS}.values()
    )


# ----------------------------------------------------------------------- assistant
def _messages(world: ControlledProvider) -> dict[str, str]:
    event = upcoming(world)
    team = world.get_team(event.home_team_id)
    assert team is not None
    player = next(p for p in world.list_players(team_id=event.home_team_id) if p.prop_markets)
    return {
        "compare_odds": f"odds for {team.name}",
        "line_movement": f"line movement for {team.name}",
        "player_trend": f"{player.name} trend",
    }


def test_assistant_intents_are_classified() -> None:
    market, other = set(registry.MARKET_INTENTS), set(registry.OTHER_INTENTS)
    assert market | other == set(get_args(AssistantIntent)) and not market & other
    assert all(
        reason.strip() for reason in {**registry.MARKET_INTENTS, **registry.OTHER_INTENTS}.values()
    )


@pytest.mark.parametrize("mode", SUPPRESSED_MODES)
def test_market_intents_pause_while_suppressed(
    app: FastAPI, world: ControlledProvider, mode: str
) -> None:
    messages = _messages(world)
    assert set(messages) == set(registry.MARKET_INTENTS)  # a new market intent needs a message
    with TestClient(app) as client:
        enable_hook(app)
        ada = member_headers(client)
        ada_id = str(client.get("/v1/me", headers=ada).json()["id"])
        for intent, message in messages.items():
            plain = client.post("/v1/assistant/query", json={"message": message}, headers=ada)
            assert plain.status_code == 200 and plain.json()["intent"] == intent, plain.text
            assert plain.json()["data"] and HEADER not in plain.headers
            make_quiet(app, ada_id, mode, world.now())
            paused = client.post("/v1/assistant/query", json={"message": message}, headers=ada)
            end_quiet(app, ada_id, world.now())
            body = paused.json()
            assert paused.status_code == 200 and body["intent"] == intent
            assert paused.headers.get(HEADER) == SOURCE[mode]
            assert body["data"] is None and body["sources"] == [] and body["suggestions"] == []
            assert body["answer"].startswith(PAUSED_ANSWER)
        # A calculation the user typed is not market content: it is answered as usual.
        make_quiet(app, ada_id, mode, world.now())
        calc = client.post(
            "/v1/assistant/query", json={"message": "what is the ev of +150 at 45%"}, headers=ada
        )
        assert calc.json()["intent"] == "explain_ev" and calc.json()["data"]


def member_headers(client: TestClient) -> Headers:
    from .conftest import auth_headers

    return auth_headers(client, "asker@example.test")


# ------------------------------------------------------------------------- walkers
def test_every_price_bearing_operation_is_classified(app: FastAPI) -> None:
    document = app.openapi()
    bearing = price_bearing_operations(document)
    classified = set(SURFACES) | set(EXEMPT_OPERATIONS)
    assert sorted(bearing - classified) == []
    assert sorted(set(EXEMPT_OPERATIONS) - bearing) == []  # no stale exemption
    assert not set(SURFACES) & set(EXEMPT_OPERATIONS)
    operations = {
        op["operationId"]
        for item in document["paths"].values()
        for op in item.values()
        if isinstance(op, dict)
    }
    assert set(SURFACES) <= operations
    assert all(reason.strip() for reason in EXEMPT_OPERATIONS.values())


def test_every_surface_route_calls_the_hook(app: FastAPI) -> None:
    assert surface_routes_without_viewer(app.routes, SURFACES, get_viewer) == []


def test_a_new_price_route_fails_until_it_is_registered_and_hooked() -> None:
    """The walkers catch a route that answers with a price and is not registered, and a
    registered surface that does not depend on the viewer."""
    extra = FastAPI()

    class Offer(BaseModel):
        price: PriceOut

    @extra.get("/v1/new-board", response_model=list[Offer], operation_id="new_board")
    def new_board() -> list[Offer]:
        return []

    bearing = price_bearing_operations(extra.openapi())
    assert bearing - set(SURFACES) - set(EXEMPT_OPERATIONS) == {"new_board"}
    assert surface_routes_without_viewer(extra.routes, ["new_board"], get_viewer) == ["new_board"]
    assert surface_routes_without_viewer(extra.routes, ["missing"], get_viewer) == ["missing"]


def test_a_market_field_without_a_price_schema_is_found() -> None:
    """A future answer that shows market content stored elsewhere (a line, an edge, a
    consensus, odds) without ``PriceOut`` is still price-bearing; a setting that only
    names a market (``odds_format``, ``line_move`` as a notification kind) is not."""
    extra = FastAPI()

    class Tip(BaseModel):
        title: str
        consensus_line: float | None = None

    class Edge(BaseModel):
        edge_pct: float

    class Settings(BaseModel):
        odds_format: str
        line_move: bool

    @extra.get("/v1/tips", response_model=list[Tip], operation_id="list_tips")
    def list_tips() -> list[Tip]:
        return []

    @extra.get("/v1/edges", response_model=Edge, operation_id="get_edge")
    def get_edge() -> Edge:
        return Edge(edge_pct=0)

    @extra.get("/v1/settings", response_model=Settings, operation_id="get_settings")
    def get_settings() -> Settings:
        return Settings(odds_format="american", line_move=True)

    assert price_bearing_operations(extra.openapi()) == {"list_tips", "get_edge"}


def test_the_openapi_document_marks_every_surface(app: FastAPI) -> None:
    for item in app.openapi()["paths"].values():
        for operation in item.values():
            if not isinstance(operation, dict):
                continue
            surface = SURFACES.get(operation["operationId"])
            if surface is None:
                assert "x-oddvex-surface" not in operation
                continue
            assert operation["x-oddvex-surface"] == surface.key
            ok = [r for s, r in operation["responses"].items() if s.startswith("2")]
            assert ok and all(HEADER in r["headers"] for r in ok)


def test_the_withheld_provider_leaves_out_exactly_the_market() -> None:
    """Every provider call is defined on the wrapper (nothing silently forwarded), and
    the calls that return market data are the three it empties."""
    protocol = {
        name
        for name in dir(SportsDataProvider)
        if not name.startswith("_") and callable(getattr(SportsDataProvider, name))
    }
    defined = {name for name in vars(WithheldMarket) if not name.startswith("_")}
    assert protocol <= defined
    market_types = ("OddsSnapshot", "LineSeries", "PropOffer")
    market_calls = {
        name
        for name in protocol
        if any(
            t in str(getattr(SportsDataProvider, name).__annotations__.get("return"))
            for t in market_types
        )
    }
    assert market_calls == {"get_odds", "get_line_history", "get_prop_offers"}
    world = ControlledProvider()
    withheld = WithheldMarket(world)
    event = upcoming(world)
    player = world.list_players(team_id=event.home_team_id)[0]
    assert world.get_odds(event.id, "moneyline") and withheld.get_odds(event.id, "moneyline") == []
    assert withheld.get_line_history(event.id, "moneyline") == []
    assert withheld.get_prop_offers(player.id) == []
    assert withheld.list_events() == world.list_events()


def test_a_suppressed_board_refuses_to_price_and_shares_no_cache() -> None:
    world = ControlledProvider()
    cache = InMemoryTTLCache()
    event = upcoming(world)
    plain = Board(world, _settings(), cache)
    assert plain.best_price(event, "moneyline", "home") is not None
    assert plain.value_screen(None, None, -1.0, 500).rows
    quiet = Board(world, _settings(), cache, viewer=Verdict(True, "plan"))
    assert quiet.value_screen(None, None, -1.0, 500).rows == []  # the cache is not read
    for act in (
        lambda: quiet.best_price(event, "moneyline", "home"),
        lambda: quiet.consensus_outcome_line(event, "spread", "home"),
    ):
        with pytest.raises(ApiError) as caught:
            act()
        assert caught.value.status_code == 409 and caught.value.code == "suppressed"
        assert caught.value.headers == {HEADER: "plan"}


def _settings() -> Any:
    from oddvex_api.config import Settings

    return Settings(_env_file=None, env="test", database_url="sqlite://")


# ------------------------------------------------------------------- flag and tokens
def test_flag_off_is_todays_behaviour(scene: Scene) -> None:
    """Flag off, user quiet: every probe answers exactly as for the same user not quiet,
    the public data routes exactly as without a token, with no header and no profile
    read."""
    set_flag(scene.app, "suppression_hook", False)
    statements: list[str] = []

    def record(*args: Any) -> None:
        statements.append(str(args[2]))

    readable = [p for p in PROBES if p.method == "GET"]
    plain = {p.name: scene.call(p) for p in readable}
    make_quiet(scene.app, scene.ada_id, "quiet_user", scene.world.now())
    event.listen(scene.app.state.engine, "before_cursor_execute", record)
    try:
        quiet = {p.name: scene.call(p) for p in readable}
        anonymous = {
            p.name: scene.call(p, headers={})
            for p in readable
            if not p.path.startswith(
                ("/v1/watch", "/v1/alerts", "/v1/community", "/v1/leak-report", "/v1/me")
            )
        }
    finally:
        event.remove(scene.app.state.engine, "before_cursor_execute", record)
    for name, response in quiet.items():
        assert HEADER not in response.headers, name
        assert response.status_code == plain[name].status_code, name
        assert response.json() == plain[name].json(), name
    for name, response in anonymous.items():
        assert response.json() == quiet[name].json(), name
    assert [sql for sql in statements if "profile_settings" in sql] == []


#: Signs tokens this API never issued (long enough for HS256).
_FOREIGN_SIGNER = "z" * 48


@pytest.mark.parametrize(
    "token", ["garbage", "foreign_signer", "expired_foreign_signer", "wrong_issuer"]
)
def test_a_bad_token_on_a_public_surface_is_an_anonymous_viewer(scene: Scene, token: str) -> None:
    make_quiet(scene.app, scene.ada_id, "quiet_user", scene.world.now())
    settings = scene.app.state.settings
    claims = {"sub": scene.ada_id, "iss": JWT_ISSUER, "iat": datetime.now(UTC)}
    soon, past = datetime.now(UTC) + timedelta(minutes=5), datetime.now(UTC) - timedelta(hours=2)
    value = {
        "garbage": "not-a-token",
        "foreign_signer": jwt.encode(
            {**claims, "exp": soon}, _FOREIGN_SIGNER, algorithm=JWT_ALGORITHM
        ),
        "expired_foreign_signer": jwt.encode(
            {**claims, "exp": past}, _FOREIGN_SIGNER, algorithm=JWT_ALGORITHM
        ),
        "wrong_issuer": jwt.encode(
            {**claims, "iss": "elsewhere", "exp": soon},
            settings.jwt_secret,
            algorithm=JWT_ALGORITHM,
        ),
    }[token]
    anonymous = scene.client.get("/v1/value")
    response = scene.client.get("/v1/value", headers={"Authorization": f"Bearer {value}"})
    assert response.status_code == 200 and HEADER not in response.headers
    assert response.json() == anonymous.json() and response.json()["rows"]
    quiet = scene.client.get("/v1/value", headers=scene.ada)
    assert quiet.headers.get(HEADER) == "user" and quiet.json()["rows"] == []


def test_an_expired_token_this_api_signed_still_names_a_quiet_viewer(scene: Scene) -> None:
    """A mobile app resumed after the token's hour still sends it: its quiet user must not
    see prices. The same expired token gives no access to anything that acts for a user."""
    make_quiet(scene.app, scene.ada_id, "quiet_user", scene.world.now())
    issued = datetime.now(UTC) - timedelta(hours=3)
    expired = jwt.encode(
        {
            "sub": scene.ada_id,
            "iss": JWT_ISSUER,
            "iat": issued,
            "exp": issued + timedelta(hours=1),
        },
        scene.app.state.settings.jwt_secret,
        algorithm=JWT_ALGORITHM,
    )
    headers = {"Authorization": f"Bearer {expired}"}
    value = scene.client.get("/v1/value", headers=headers)
    assert value.status_code == 200 and value.headers.get(HEADER) == "user"
    assert value.json()["rows"] == []
    odds = scene.client.get(f"/v1/events/{scene.ids['event']}/odds", headers=headers)
    assert odds.headers.get(HEADER) == "user" and odds.json()["books"] == []
    assert scene.client.get("/v1/alerts", headers=headers).status_code == 401
    assert scene.client.get("/v1/me", headers=headers).status_code == 401
    # Not quiet: the expired token sees what an anonymous viewer sees.
    end_quiet(scene.app, scene.ada_id, scene.world.now())
    plain = scene.client.get("/v1/value", headers=headers)
    assert HEADER not in plain.headers
    assert plain.json() == scene.client.get("/v1/value").json() and plain.json()["rows"]


@pytest.mark.parametrize("mode", SUPPRESSED_MODES)
def test_an_error_answer_of_a_surface_carries_the_header(scene: Scene, mode: str) -> None:
    """The header is on every answer of a surface to a suppressed viewer, errors included
    (a 404 for an unknown event, the 404 for another member's pending pick, a refusal)."""
    paths = (
        "/v1/events/no-such-event/odds",
        "/v1/events/no-such-event/line-history",
        "/v1/players/no-such-player/props",
        f"/v1/community/picks/{scene.ids['grace_pick']}",
    )
    plain = {path: scene.client.get(path, headers=scene.ada) for path in paths[:3]}
    make_quiet(scene.app, scene.ada_id, mode, scene.world.now())
    for path in paths:
        response = scene.client.get(path, headers=scene.ada)
        assert response.status_code == 404, (path, response.text)
        assert response.headers.get(HEADER) == SOURCE[mode], path
    for path, response in plain.items():
        assert response.status_code == 404 and HEADER not in response.headers, path
    # A request that fails validation on a surface (a 422) carries it too.
    invalid = (
        "/v1/value?limit=notanumber",
        f"/v1/events/{scene.ids['event']}/odds?market=bogus",
        "/v1/events?league=" + "x" * 500,
    )
    for path in invalid:
        response = scene.client.get(path, headers=scene.ada)
        assert response.status_code == 422, (path, response.text)
        assert response.headers.get(HEADER) == SOURCE[mode], path
    # An exempt route's error never carries it.
    assert HEADER not in scene.client.get("/v1/bets/no-such-bet", headers=scene.ada).headers


#: How to raise each kind of exception the API's handlers answer, for the handler walker
#: below. A handler added for a new kind fails that test until it is listed here.
_RAISED: dict[type[BaseException], Callable[[], BaseException]] = {
    StarletteHTTPException: lambda: StarletteHTTPException(404),
    RequestValidationError: lambda: RequestValidationError([]),
    ApiError: lambda: ApiError(404, "not_found", "Not found"),
    PasswordHashBusy: lambda: PasswordHashBusy(),
    QuantError: lambda: QuantError("bad input"),
}


def test_every_error_handler_adds_the_header(app: FastAPI) -> None:
    """A walker over the handlers the application installs: each HTTP error answer to a
    suppressed request carries the header, so a new handler cannot leave it out. (The
    WebSocket handler answers no HTTP request: the API has no WebSocket route.)"""
    assert not [route for route in app.routes if isinstance(route, WebSocketRoute)]
    checked = []
    for kind, handler in app.exception_handlers.items():
        if kind is WebSocketRequestValidationError:
            continue
        assert isinstance(kind, type) and kind in _RAISED, f"{kind}: add it to _RAISED"
        request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
        setattr(request.state, SUPPRESSION_STATE, (HEADER, "user"))
        response = asyncio.run(handler(request, _RAISED[kind]()))
        assert response.headers.get(HEADER) == "user", kind.__name__
        plain = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
        assert HEADER not in asyncio.run(handler(plain, _RAISED[kind]())).headers, kind
        checked.append(kind)
    assert RequestValidationError in checked and ApiError in checked
