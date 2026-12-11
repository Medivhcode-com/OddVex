"""Helpers for the market search tests (F13): the fixture phrases, a client with the flag
on, and hand-built catalogues for what the synthetic data cannot reach. Synthetic only."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from oddvex_api.flags import service as flags
from oddvex_api.providers.base import Event, League, Player, Team
from oddvex_api.search.resolver import Catalogue, Pins, resolve
from oddvex_api.search.schemas import SearchResultOut

PHRASES_PATH = Path(__file__).parent / "search_data" / "phrases.json"
FLAG = "market_search"
PATH = "/v1/search/markets"
TODAY = date(2026, 3, 14)
FETCHED = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)


def phrases() -> dict[str, Any]:
    return json.loads(PHRASES_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def switch_on(app: FastAPI, key: str = FLAG, enabled: bool = True) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, key, enabled)
        db.commit()


def body(q: str, pins: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"q": q, **(pins or {})}


def choice_id(choice: dict[str, Any], pins: dict[str, Any]) -> str:
    """The id a choice adds to the request's pins; for a market choice (which adds none),
    the id of the player or game its target opens."""
    refine = choice["refine"]
    if refine["player_id"] and refine["player_id"] != pins.get("player_id"):
        return str(refine["player_id"])
    if refine["event_id"] and refine["event_id"] != pins.get("event_id"):
        return str(refine["event_id"])
    added = [t for t in refine["team_id"] if t not in pins.get("team_id", [])]
    if added:
        return str(added[0])
    target = choice["target"]
    return str((target["player"] or target["event"])["id"])


def target_id(target: dict[str, Any]) -> str:
    return str((target["player"] or target["event"])["id"])


def expected_href(kind: str, ident: str, market: str) -> str:
    page = "props" if kind == "player_market" else "games"
    return f"/app/{page}/{ident}?market={market}"


# ------------------------------------------------------------ hand-built catalogues
def league(
    key: str,
    *,
    markets: Sequence[str] = ("moneyline", "spread", "total"),
    props: Sequence[str] = ("points", "rebounds"),
    has_draw: bool = False,
) -> League:
    return League(
        provider="test",
        provider_id=key,
        fetched_at=FETCHED,
        id=f"lg_{key}",
        key=key,
        name=f"{key} (test)",
        sport=key,
        has_draw=has_draw,
        markets=list(markets),
        prop_markets=list(props),
    )


def team(ident: str, league_key: str, city: str, nickname: str, abbreviation: str) -> Team:
    return Team(
        provider="test",
        provider_id=ident,
        fetched_at=FETCHED,
        id=ident,
        league=league_key,
        name=f"{city} {nickname}",
        city=city,
        nickname=nickname,
        abbreviation=abbreviation,
    )


def player(
    ident: str,
    team_: Team,
    name: str,
    *,
    position: str = "G",
    jersey: int = 1,
    props: Sequence[str] = ("points", "rebounds"),
) -> Player:
    return Player(
        provider="test",
        provider_id=ident,
        fetched_at=FETCHED,
        id=ident,
        league=team_.league,
        team_id=team_.id,
        name=name,
        position=position,
        jersey_number=jersey,
        prop_markets=list(props),
    )


def event(
    ident: str,
    away: Team,
    home: Team,
    *,
    hours: int = 24,
    markets: Sequence[str] = ("moneyline", "spread", "total"),
    status: str = "upcoming",
) -> Event:
    return Event(
        provider="test",
        provider_id=ident,
        fetched_at=FETCHED,
        id=ident,
        league=home.league,
        home_team_id=home.id,
        away_team_id=away.id,
        start_time=FETCHED + timedelta(hours=hours),
        status=status,  # type: ignore[arg-type]
        markets=list(markets),
    )


class Spy:
    """Counts the catalogue reads one resolution makes."""

    def __init__(
        self,
        players: Iterable[Player],
        teams: Iterable[Team],
        leagues: Iterable[League],
        events: Iterable[Event],
    ) -> None:
        self.data = (list(players), list(teams), list(leagues), list(events))
        self.calls: list[str] = []

    def catalogue(self) -> Catalogue:
        players, teams, leagues, events = self.data

        def read(name: str, value: list[Any]) -> Any:
            def call() -> list[Any]:
                self.calls.append(name)
                return value

            return call

        return Catalogue(
            players=read("players", players),
            teams=read("teams", teams),
            leagues=read("leagues", leagues),
            events=read("events", events),
        )


def run(spy: Spy, q: str, pins: Pins | None = None) -> SearchResultOut:
    return resolve(q, pins or Pins(), spy.catalogue(), TODAY)


def pairs_are_distinct(result: dict[str, Any]) -> bool:
    pairs = [(c["label"], c["detail"]) for c in result["choices"]]
    return len(pairs) == len(set(pairs))
