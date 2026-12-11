"""Synthetic fixtures for the Today screen (F04).

Everything is fictional: the seeded synthetic schedule (fictional teams, players and
books) at the suite's frozen clock ``T`` (``conftest.FROZEN_NOW``), accounts registered
with ``@example.test`` addresses, and rows written with fixed ids and fixed timestamps,
so that every tie-break of the rules is known and two builds of the fixture hold the same
rows whatever order they are inserted in.

The fixture user "dana" fills every rule's cap and has a tie in every rule that orders by
time:

* pending bets: B1 and B7 ready to grade (placed at the same instant, B7 has the smaller
  id), B2 an own-price parlay with a pushed leg (needs the user's result), B3 on a game
  the provider no longer lists, B4 free text placed 30 hours ago (still open), B8 a
  player-prop leg on a game not yet played (no card), B5 on a game not yet played (no
  card), B6 a free-text future placed 40 days ago (no card);
* a weekly staking reminder of 50 with 70 staked this week;
* four watched games: E1 live, E2 and E3 starting at the same instant two hours from now,
  E4 starting in 22.5 hours (outside the 12-hour window);
* alert rules: R1 (line move) and R2 (price) reached an hour ago, R3 three hours ago, R4
  30 hours ago (outside the 24-hour window), R5 a game-start rule (not a market rule) and
  R6 still active.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from sqlalchemy import delete, select

from oddvex_api.bets.schemas import BetCreate, BetLegIn
from oddvex_api.bets.service import create_bet
from oddvex_api.db import AlertRule, Bet, BetLeg, StakeReminder, WatchlistItem
from oddvex_api.provenance.records import NO_RECORD
from oddvex_api.providers import Event

from .conftest import FROZEN_NOW
from .fakes import ControlledProvider

T = FROZEN_NOW
#: Monday of the ISO week ``T`` falls in: the staking reminder card's reference.
MONDAY = "2026-03-09"

E1 = "evt_nba_20260314_3"  # live at T
E2 = "evt_mlb_20260314_3"  # moved to T + 2 h
E3 = "evt_nhl_20260314_3"  # moved to T + 2 h
E4 = "evt_nba_20260315_3"  # T + 22.5 h
WON_HOME = "evt_nba_20260314_1"  # final 121-106
TOTAL_GAME = "evt_nfl_20260314_1"  # final 35-28
PUSH_GAME = "evt_nba_20260314_2"  # final 104-114: home +10 pushes
WON_GAME = "evt_nfl_20260314_2"  # final 33-9
HIDDEN_GAME = "evt_mlb_20260314_1"  # forgotten by the provider
PLAYER = "plr_nba_psl_1"


def hexid(prefix: str) -> str:
    """A 32-character lowercase hexadecimal id that starts with ``prefix``."""
    return (prefix + "0" * 32)[:32]


BET = {name: hexid(prefix) for name, prefix in {
    "B1": "b1", "B2": "b2", "B3": "b3", "B4": "b4", "B5": "b5", "B6": "b6", "B7": "a7",
    "B8": "b8",
}.items()}  # fmt: skip
RULE = {f"R{n}": hexid(f"c{n}") for n in range(1, 7)}
WATCH = {name: hexid(f"d{n}") for n, name in enumerate(("E1", "E2", "E3", "E4"), start=1)}

#: Dana's answer, in order: the "Done when" line on card order.
EXPECTED_IDS = [
    f"settlement:{BET['B7']}",
    f"settlement:{BET['B1']}",
    f"settlement:{BET['B2']}",
    "open_bets",
    f"stake_reminder:{MONDAY}",
    f"watchlist_game:{E1}",
    f"watchlist_game:{min(E2, E3)}",
    f"alert_reached:{min(RULE['R1'], RULE['R2'])}",
    f"alert_reached:{max(RULE['R1'], RULE['R2'])}",
    f"last_research:player:{PLAYER}",
]
EXPECTED_MORE = {"settlements": 2, "watchlist": 1, "alerts": 1}
RESEARCH = f"player:{PLAYER}"


class TodayWorld(ControlledProvider):
    """The seeded synthetic schedule at ``T`` with two games moved to the same start, one
    game forgotten and two scores pinned. ``reverse`` makes ``list_events`` answer in
    reverse order, so a rule that leans on the provider's order is caught."""

    def __init__(self, *, reverse: bool = False) -> None:
        super().__init__(now=T)
        self.reverse = reverse
        self._starts = {E2: T + timedelta(hours=2), E3: T + timedelta(hours=2)}
        self.hide(HIDDEN_GAME)
        self.finish(PUSH_GAME, home=104, away=114)
        self.finish(WON_GAME, home=33, away=9)

    def _apply(self, event: Event | None) -> Event | None:
        event = super()._apply(event)
        if event is not None and event.id in self._starts:
            event = event.model_copy(update={"start_time": self._starts[event.id]})
        return event

    def list_events(self, *args: Any, **kwargs: Any) -> list[Event]:
        events = super().list_events(*args, **kwargs)
        return events[::-1] if self.reverse else events


def _leg(**fields: Any) -> BetLegIn:
    return BetLegIn(**{"odds": -110, **fields})


def _bets(user_id: str) -> list[tuple[str, Bet]]:
    """Dana's bets, built by the tracker's own service function."""

    def make(name: str, hours_ago: float, legs: list[BetLegIn], **extra: Any) -> tuple[str, Bet]:
        data = BetCreate(
            legs=legs,
            stake=10,
            sportsbook="Northline",
            placed_at=T - timedelta(hours=hours_ago),
            **extra,
        )
        return name, create_bet(user_id, data, record=NO_RECORD)

    return [
        make("B1", 50, [_leg(selection="Home win", market="moneyline", league="nba",
                             event_id=WON_HOME, outcome_key="home")]),
        make("B7", 50, [_leg(selection="Over 50.5", market="total", league="nfl",
                             event_id=TOTAL_GAME, outcome_key="over", line=50.5)]),
        make("B2", 40, [
            _leg(selection="Home +10", market="spread", league="nba", event_id=PUSH_GAME,
                 outcome_key="home", line=10),
            _leg(selection="Home win", market="moneyline", league="nfl", event_id=WON_GAME,
                 outcome_key="home", odds=-200),
        ], bet_type="parlay", odds=250),
        make("B3", 35, [_leg(selection="Home win", market="moneyline", league="mlb",
                             event_id=HIDDEN_GAME, outcome_key="home")]),
        make("B4", 30, [_leg(selection="Harbor City to win", market="moneyline")]),
        make("B8", 30, [_leg(selection="Osric Tidewell over 20.5 points", market="player_points",
                             league="nba", event_id=E4, line=20.5)]),
        make("B5", 2, [_leg(selection="Home win", market="moneyline", league="nba",
                            event_id=E4, outcome_key="home")]),
        make("B6", 40 * 24, [_leg(selection="Season champion", market="futures", odds=900)],
             bet_type="future"),
    ]  # fmt: skip


def _rules(user_id: str) -> list[AlertRule]:
    def rule(name: str, kind: str, state: str, triggered_hours_ago: float | None, **extra: Any):
        created = T - timedelta(days=3)
        return AlertRule(
            id=RULE[name],
            user_id=user_id,
            kind=kind,
            state=state,
            label="Synthetic away at Synthetic home",
            league="nba",
            created_at=created,
            updated_at=created,
            triggered_at=(
                None if triggered_hours_ago is None else T - timedelta(hours=triggered_hours_ago)
            ),
            fired_event_ids=[],
            **extra,
        )

    price = {"market": "moneyline", "outcome_key": "home", "threshold_decimal": Decimal("2.5")}
    return [
        rule("R1", "line_move", "triggered", 1, event_id=E2, market="spread", outcome_key="home",
             min_move=Decimal("1"), baseline_line=Decimal("-3.5")),
        rule("R2", "price_at_least", "triggered", 1, event_id=E3, **price),
        rule("R3", "price_at_least", "triggered", 3, event_id=E1, **price),
        rule("R4", "price_at_least", "triggered", 30, event_id=E4, **price),
        rule("R5", "game_start", "triggered", 10 / 60, event_id=E2, minutes_before=15),
        rule("R6", "price_at_least", "active", None, event_id=E4, **price),
    ]  # fmt: skip


def _rows(user_id: str) -> list[Any]:
    """Every row of the fixture, ids and timestamps assigned before the first flush."""
    rows: list[Any] = []
    for index, (name, bet) in enumerate(_bets(user_id)):
        bet.id = BET[name]
        bet.created_at = bet.updated_at = T - timedelta(days=60) + timedelta(minutes=index)
        for position, leg in enumerate(bet.legs):
            leg.id = hexid(f"{BET[name][:2]}e{position}")
        rows.append(bet)
    for index, name in enumerate(("E1", "E2", "E3", "E4")):
        event_id = {"E1": E1, "E2": E2, "E3": E3, "E4": E4}[name]
        rows.append(
            WatchlistItem(
                id=WATCH[name],
                user_id=user_id,
                kind="event",
                ref_id=event_id,
                label=f"Watched game {name}",
                league=event_id.split("_")[1],
                created_at=T - timedelta(days=5) + timedelta(minutes=index),
            )
        )
    rows.extend(_rules(user_id))
    rows.append(
        StakeReminder(
            user_id=user_id,
            weekly_stake_threshold=Decimal("50.00"),
            updated_at=T - timedelta(days=10),
        )
    )
    return rows


def build_dana(app: FastAPI, user_id: str, *, reverse: bool = False) -> None:
    """Write dana's rows, one flush per row, in fixture order or in reverse."""
    rows = _rows(user_id)
    with app.state.session_factory() as db:
        for row in reversed(rows) if reverse else rows:
            db.add(row)
            db.flush()
        db.commit()


def clear_dana(app: FastAPI, user_id: str) -> None:
    """Delete every row :func:`build_dana` wrote, so the fixture can be written again."""
    with app.state.session_factory() as db:
        for bet in db.scalars(select(Bet).where(Bet.user_id == user_id)):
            db.delete(bet)
        db.flush()
        for model in (AlertRule, WatchlistItem, StakeReminder):
            db.execute(delete(model).where(model.user_id == user_id))  # type: ignore[attr-defined]
        db.commit()
        assert db.scalar(select(BetLeg.id).join(Bet).where(Bet.user_id == user_id)) is None


def user_id_of(client: Any, headers: dict[str, str]) -> str:
    return str(client.get("/v1/me", headers=headers).json()["id"])
