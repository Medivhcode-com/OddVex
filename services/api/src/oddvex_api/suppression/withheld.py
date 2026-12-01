"""What a suppressed viewer's :class:`~oddvex_api.board.Board` reads: the provider with
its market left out.

One choke point for every surface built by the Board. The three provider calls that
return market data (book prices, line history and prop offers) answer nothing; every
other call (schedule, scores, teams, players, game logs) is the provider's own. So a
suppressed answer is exactly the answer the same request would get from a provider that
has no market at all, whatever the answer's shape: a field added to an answer later
cannot leak a price, because there is no price to put in it.

The Board of a suppressed viewer also uses :class:`NoCache`: the shared caches hold the
market boards of other viewers, and this one must neither read nor fill them.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ..providers.base import (
    Event,
    GameLogEntry,
    League,
    LineSeries,
    OddsSnapshot,
    Player,
    PropOffer,
    ProviderHealth,
    Sportsbook,
    SportsDataProvider,
    Team,
)


class WithheldMarket:
    """A :class:`SportsDataProvider` that forwards everything to ``inner`` except market
    data, which it answers with nothing."""

    def __init__(self, inner: SportsDataProvider) -> None:
        self.inner = inner
        self.name = inner.name
        self.data_mode = inner.data_mode

    # ----------------------------------------------------------- the market: nothing
    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        return []

    def get_line_history(self, event_id: str, market: str) -> list[LineSeries]:
        return []

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        return []

    # ------------------------------------------------------ everything else: forwarded
    def now(self) -> datetime:
        return self.inner.now()

    def health(self) -> ProviderHealth:
        return self.inner.health()

    def list_leagues(self) -> list[League]:
        return self.inner.list_leagues()

    def list_sportsbooks(self) -> list[Sportsbook]:
        return self.inner.list_sportsbooks()

    def list_teams(self, league: str | None = None) -> list[Team]:
        return self.inner.list_teams(league)

    def get_team(self, team_id: str) -> Team | None:
        return self.inner.get_team(team_id)

    def list_players(
        self, league: str | None = None, team_id: str | None = None, query: str | None = None
    ) -> list[Player]:
        return self.inner.list_players(league=league, team_id=team_id, query=query)

    def get_player(self, player_id: str) -> Player | None:
        return self.inner.get_player(player_id)

    def list_events(
        self, league: str | None = None, status: str | None = None, on_date: date | None = None
    ) -> list[Event]:
        return self.inner.list_events(league=league, status=status, on_date=on_date)

    def get_event(self, event_id: str) -> Event | None:
        return self.inner.get_event(event_id)

    def get_player_game_log(self, player_id: str, limit: int | None = None) -> list[GameLogEntry]:
        return self.inner.get_player_game_log(player_id, limit)

    def next_event_for_team(self, team_id: str) -> Event | None:
        return self.inner.next_event_for_team(team_id)


class NoCache:
    """A :class:`~oddvex_api.cache.Cache` that holds nothing: every read misses."""

    def get(self, key: str) -> Any | None:
        return None

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        return None

    def delete(self, key: str) -> None:
        return None

    def clear(self) -> None:
        return None
