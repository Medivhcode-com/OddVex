"""Live box scores: the score, the game clock and each reported player's stat line."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Literal, Protocol, Self, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, GetCoreSchemaHandler, model_validator
from pydantic_core import CoreSchema, core_schema

from ..base import Score
from .common import (
    MAX_BOX_SCORE_PLAYERS,
    MAX_PLAYER_STATS,
    Bound,
    FeedProvider,
    FeedRecord,
    Finite,
    IntBound,
    Key,
    TextBound,
)

BoxScoreStatus = Literal["live", "final"]

#: The most points, runs or goals one side of a box score may have.
MAX_SCORE = 999


def _bounded_score(score: Score) -> Score:
    """A fresh copy of ``score`` when each side is a whole number from 0 to ``MAX_SCORE``."""
    sides = (getattr(score, "home", None), getattr(score, "away", None))
    if not all(type(side) is int and 0 <= side <= MAX_SCORE for side in sides):
        raise ValueError(f"each side of a score is a whole number from 0 to {MAX_SCORE}")
    return Score(home=sides[0], away=sides[1])


@dataclass(frozen=True)
class ScoreBound(Bound):
    """The shared :class:`~oddvex_api.providers.base.Score` with each side from 0 to
    ``MAX_SCORE``. The shared model itself has no limit (the sports provider fills it);
    a box score holds a fresh copy that is checked here."""

    base: ClassVar[type] = Score

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(_bounded_score, handler(Score))


class PlayerStatLine(BaseModel):
    """One player's stats so far. The keys are the league's prop market keys (as in
    ``GameLogEntry.stats``); a value is any finite number, and can be negative (rushing
    yards after a kneel-down)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    player_id: Key
    team_id: Key
    stats: dict[Key, Finite] = Field(max_length=MAX_PLAYER_STATS)


class BoxScore(FeedRecord):
    """The box score of one event in progress or finished. It carries no price.

    - ``period_text``: the clock as the source words it ("Q2 11:42", "Top 3rd", "57'").
      A screen shows it as it is.
    - ``period`` and ``period_seconds_left``: the same clock as numbers, where the source
      gives a period with a countdown; ``None`` otherwise (baseball, a running clock) and
      when the game is over.
    - ``players``: the players the source has reported. A player who is not listed is
      not reported; that is never "did not play".
    """

    event_id: Key
    league: Key
    status: BoxScoreStatus
    #: Each side from 0 to ``MAX_SCORE``.
    score: Annotated[Score, ScoreBound()]
    period_text: Annotated[str, TextBound(40)] | None = None
    period: Annotated[int, IntBound(1, 99)] | None = None
    period_seconds_left: Annotated[int, IntBound(0, 7200)] | None = None
    players: list[PlayerStatLine] = Field(max_length=MAX_BOX_SCORE_PLAYERS)

    @model_validator(mode="after")
    def _players_are_listed_once(self) -> Self:
        if len({line.player_id for line in self.players}) != len(self.players):
            raise ValueError("a player is listed once in a box score")
        if self.status == "final" and self.period_seconds_left is not None:
            raise ValueError("a finished game has no time left")
        return self


@runtime_checkable
class BoxScoreProvider(FeedProvider, Protocol):
    """Box scores of games in progress and finished."""

    def get_box_score(self, event_id: str) -> BoxScore | None:
        """The box score of one event.

        Unknown looks like ``None``: the event has not started, is not covered or is not
        known. A consumer then shows no progress; it never shows zeros.
        """
        ...
