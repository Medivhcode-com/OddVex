"""The Today answer (F04). Every card is built by one rule in :mod:`.rules`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..api.schemas import EventSummaryOut, LeagueKey
from ..bets.schemas import BetOut
from ..provenance.schemas import number

#: The rule set's name and version, so a client can tell which rules built an answer.
RULES_VERSION = "today@1"

SettlementReason = Literal[
    "ready_to_grade", "manual_result_required", "event_unavailable", "open_over_a_day"
]
WatchlistGameReason = Literal["live", "starts_soon"]
AlertReason = Literal["price_at_least", "line_move"]
ResearchKind = Literal["event", "player"]


class _Card(BaseModel):
    id: str = Field(description="`<kind>:<reference>`; the same card keeps the same id.")
    title: str
    body: str
    href: str = Field(description="A web route inside OddVex where the card leads.")


class SettlementCardOut(_Card):
    """One of the user's open bets that needs a look."""

    kind: Literal["settlement"] = "settlement"
    reason: SettlementReason = Field(
        description=(
            "`ready_to_grade`: every game has finished and auto-settle can grade it. "
            "`manual_result_required`: auto-settle cannot work out the payout. "
            "`event_unavailable`: the data provider no longer lists a game in it. "
            "`open_over_a_day`: OddVex cannot grade it, no game in it is still to be "
            "played or under way, and it was placed more than 24 hours ago."
        )
    )
    bet: BetOut


class OpenBetsCardOut(_Card):
    kind: Literal["open_bets"] = "open_bets"
    count: int = Field(json_schema_extra=number("tally", reason="A count of the user's open bets."))
    checked: int = Field(
        description="How many of the oldest open bets the settlement rule looked at.",
        json_schema_extra=number("tally", reason="A count of the bets the rule read."),
    )


class StakeReminderCardOut(_Card):
    kind: Literal["stake_reminder"] = "stake_reminder"


class WatchlistGameCardOut(_Card):
    kind: Literal["watchlist_game"] = "watchlist_game"
    reason: WatchlistGameReason
    event: EventSummaryOut


class ReachedAlertOut(BaseModel):
    id: str
    kind: AlertReason
    label: str = Field(description="Display name of the game captured when the alert was made.")
    league: str | None = None
    event_id: str | None = None
    triggered_at: datetime


class AlertReachedCardOut(_Card):
    kind: Literal["alert_reached"] = "alert_reached"
    reason: AlertReason
    alert: ReachedAlertOut


class ResearchOut(BaseModel):
    kind: ResearchKind
    ref_id: str
    label: str
    league: LeagueKey


class LastResearchCardOut(_Card):
    kind: Literal["last_research"] = "last_research"
    research: ResearchOut


TodayCard = Annotated[
    SettlementCardOut
    | OpenBetsCardOut
    | StakeReminderCardOut
    | WatchlistGameCardOut
    | AlertReachedCardOut
    | LastResearchCardOut,
    Field(discriminator="kind"),
]

_LEFT_OUT = "Matching items beyond the rule's cap, not shown as cards."


class TodayMoreOut(BaseModel):
    settlements: int = Field(json_schema_extra=number("tally", reason=_LEFT_OUT))
    watchlist: int = Field(json_schema_extra=number("tally", reason=_LEFT_OUT))
    alerts: int = Field(json_schema_extra=number("tally", reason=_LEFT_OUT))


class TodayRefreshOut(BaseModel):
    live: bool = Field(
        description=(
            "True when this account's plan includes live refresh (`today.live_refresh`): "
            "the client fetches the screen again every `interval_seconds` while it is on "
            "screen. False: the client fetches it when the screen opens or comes back "
            "into view."
        )
    )
    interval_seconds: int | None = Field(
        description="Seconds between refreshes while `live`; null otherwise."
    )


class TodayOut(BaseModel):
    as_of: datetime = Field(description="The instant the cards were built for.")
    rules: str = Field(description=f"The rule set that built the cards (`{RULES_VERSION}`).")
    needs_attention: bool = Field(
        description=(
            "True when a card asks for a look: a settlement, the staking reminder, a "
            "watched game or a reached alert. Open bets and last research are context."
        )
    )
    message: str | None = Field(
        description="A plain sentence when nothing needs attention; null otherwise."
    )
    cards: list[TodayCard] = Field(max_length=10)
    more: TodayMoreOut
    refresh: TodayRefreshOut
