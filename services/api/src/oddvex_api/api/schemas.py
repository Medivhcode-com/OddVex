"""Response models for the sports-data routes (events, odds, players, props)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..provenance.schemas import CarrierModel, ProvenanceOut, number, subjects
from ..schemas import BestPriceOut, DollarsOut, PriceOut, SportsbookRef, TeamRef, dollars_field

LeagueKey = Literal["nba", "nfl", "mlb", "nhl", "soccer"]
EventStatus = Literal["live", "upcoming", "final"]
EventMarket = Literal["moneyline", "spread", "total"]
BookStatus = Literal["open", "suspended", "unavailable"]
PropWindow = Literal["5", "10", "20", "season"]
PropSplit = Literal["all", "home", "away", "vs_opponent"]
DataMode = Literal["synthetic", "replay"]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"] = Field(
        description="`degraded` when the database check failed; the process itself is up."
    )
    version: str
    data_mode: DataMode = Field(description="Reported by the active data provider.")
    server_time: datetime
    database: Literal["ok", "error"] | None = Field(
        default=None,
        description="Result of a `SELECT 1` against the database. Optional for older clients.",
    )


class MetaOut(BaseModel):
    data_mode: DataMode = Field(
        description=(
            "Reported by the active data provider. `synthetic`: everything is generated. `replay`: "
            "real past games shifted in time, with simulated sportsbook prices."
        )
    )
    provider: str
    version: str
    server_time: datetime
    notice: str = Field(description="Plain-language statement about the data shown.")
    attribution: str | None = Field(
        default=None,
        description="Credit line required by the licence of the underlying data, if any.",
    )


class LeagueOut(BaseModel):
    key: LeagueKey
    name: str
    sport: str
    has_draw: bool = Field(description="True when the moneyline is 3-way (home/draw/away).")
    markets: list[EventMarket]
    prop_markets: list[str]


class SportsbookOut(BaseModel):
    key: str
    name: str


class ScoreOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One score per event.")}

    home: int = Field(json_schema_extra=number("quoted", "event.score"))
    away: int = Field(json_schema_extra=number("quoted", "event.score"))


class BestMoneylineOut(BaseModel):
    """Best open, non-stale moneyline price per side. ``draw`` is only set for 3-way markets."""

    home: BestPriceOut | None = None
    away: BestPriceOut | None = None
    draw: BestPriceOut | None = None


class EventSummaryOut(CarrierModel):
    id: str
    league: LeagueKey
    home_team: TeamRef
    away_team: TeamRef
    start_time: datetime
    status: EventStatus
    score: ScoreOut | None = None
    status_detail: str | None = Field(
        default=None, description='Period / clock text for live events, "Final" for finished ones.'
    )
    best_moneyline: BestMoneylineOut | None = None
    provenance: ProvenanceOut | None = None


class PlayerOut(BaseModel):
    id: str
    name: str
    league: LeagueKey
    team: TeamRef
    position: str
    jersey_number: int = Field(
        json_schema_extra=number("identifier", reason="A shirt number: a label, not a quantity.")
    )
    prop_markets: list[str]


class EventDetailOut(EventSummaryOut):
    league_name: str
    has_draw: bool
    available_markets: list[EventMarket]
    players: list[PlayerOut] = Field(description="Players on either team with prop research.")
    as_of: datetime
    data_mode: DataMode


class OddsOutcomeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key", "is_best")}

    key: str = Field(description="home | away | draw | over | under")
    name: str
    line: float | None = Field(default=None, json_schema_extra=number("quoted", "odds.book_rows"))
    price: PriceOut = Field(json_schema_extra=number("quoted", "odds.book_rows"))
    is_best: bool = Field(
        description=(
            "Best price for this outcome among open, non-stale books. For spread and total "
            "only books quoting the consensus line are compared."
        )
    )
    dollars: DollarsOut | None = dollars_field("price", "dollars.book_rows")


class BookOddsOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook.key", "is_stale")}

    sportsbook: SportsbookRef
    status: BookStatus
    last_updated: datetime | None = None
    is_stale: bool = Field(
        description=(
            "True when the quote is older than `stale_after_seconds`, has no timestamp, "
            "carries a timestamp from the future, or, for a live event, was last updated "
            "before the latest score change. A stale quote is never marked best and does "
            "not count in the consensus."
        )
    )
    outcomes: list[OddsOutcomeOut]


class ConsensusOutcomeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("key")}

    key: str
    name: str
    no_vig_probability: float = Field(
        description="Mean of each book's no-vig (proportional) probability. Not a prediction.",
        json_schema_extra=number("derived", "odds.consensus_probability"),
    )
    fair_dollars: DollarsOut | None = dollars_field("no_vig_probability", "dollars.book_rows")


class ConsensusOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One consensus per market.")}

    outcomes: list[ConsensusOutcomeOut]
    books_used: int = Field(json_schema_extra=number("derived", "odds.consensus_probability"))
    line: float | None = Field(
        default=None,
        json_schema_extra=number("derived", "odds.consensus_line"),
        description=(
            "Most common line among open, non-stale books (home line for spread, total "
            "points for totals). Null for moneyline."
        ),
    )


class BookHoldOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook_key")}

    sportsbook_key: str
    hold: float = Field(
        description="1 - 1/sum(implied probabilities), as a fraction.",
        json_schema_extra=number("derived", "odds.hold"),
    )


class BestOutcomeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("outcome_key", "sportsbook_key")}

    outcome_key: str
    sportsbook_key: str
    price: PriceOut = Field(json_schema_extra=number("derived", "odds.best_prices"))
    line: float | None = Field(default=None, json_schema_extra=number("quoted", "odds.best_prices"))
    dollars: DollarsOut | None = dollars_field("price", "dollars.book_rows")


class EventOddsOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One comparison per market.")}

    event: EventSummaryOut
    market: EventMarket
    as_of: datetime
    data_mode: DataMode
    stale_after_seconds: int = Field(
        description=(
            "Quotes older than this are flagged stale and excluded from best price. A quote "
            "can be stale before that; see `is_stale`."
        ),
        json_schema_extra=number("setting", "odds.stale_after"),
    )
    books: list[BookOddsOut]
    consensus: ConsensusOut
    holds: list[BookHoldOut]
    best: list[BestOutcomeOut]
    provenance: ProvenanceOut | None = None


class LinePointOut(BaseModel):
    model_config = {"json_schema_extra": subjects("timestamp")}

    timestamp: datetime
    line: float | None = Field(default=None, json_schema_extra=number("quoted", "history.points"))
    price: PriceOut = Field(json_schema_extra=number("quoted", "history.points"))


class LineSeriesOut(BaseModel):
    model_config = {"json_schema_extra": subjects("sportsbook.key", "outcome_key")}

    sportsbook: SportsbookRef
    outcome_key: str
    outcome_name: str
    points: list[LinePointOut]


class LineHistoryOut(CarrierModel):
    event: EventSummaryOut
    market: EventMarket
    as_of: datetime
    data_mode: DataMode
    series: list[LineSeriesOut]
    provenance: ProvenanceOut | None = None


class PlayerDetailOut(PlayerOut):
    next_event: EventSummaryOut | None = None
    opponent: TeamRef | None = None
    as_of: datetime
    data_mode: DataMode


_OFFERS = "prop.offer_rows"


class PropOfferOut(BaseModel):
    model_config = {
        "json_schema_extra": subjects("sportsbook.key", "is_stale", "is_best_over", "is_best_under")
    }

    sportsbook: SportsbookRef
    status: BookStatus
    line: float | None = Field(default=None, json_schema_extra=number("quoted", _OFFERS))
    over: PriceOut | None = Field(default=None, json_schema_extra=number("quoted", _OFFERS))
    under: PriceOut | None = Field(default=None, json_schema_extra=number("quoted", _OFFERS))
    last_updated: datetime | None = None
    is_stale: bool = Field(
        description=(
            "Same rule as the event markets: too old, no timestamp, a timestamp from the "
            "future, or, during a live game, last updated before the latest score change. "
            "A stale offer is never marked best."
        )
    )
    is_best_over: bool
    is_best_under: bool
    over_dollars: DollarsOut | None = dollars_field("over", "dollars.prop_offers")
    under_dollars: DollarsOut | None = dollars_field("under", "dollars.prop_offers")


class GameLogEntryOut(BaseModel):
    model_config = {"json_schema_extra": subjects("event_id")}

    event_id: str
    date: datetime
    opponent: TeamRef
    is_home: bool
    value: float = Field(json_schema_extra=number("quoted", "prop.game_log"))
    result: Literal["over", "under", "push"] = Field(
        description="The stat value compared with ``hit_rate.line``."
    )


_RATE = number("derived", "prop.hit_rate")


class HitRateOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One hit rate per answer.")}

    line: float = Field(
        description="The line the game log was graded against.",
        json_schema_extra=number("derived", "prop.grading_line"),
    )
    line_source: Literal["consensus", "season_median"] = Field(
        description=(
            "consensus: the most common line currently offered. season_median: no book is "
            "offering the market, so the half-point nearest the season median is used."
        )
    )
    over_count: int = Field(json_schema_extra=_RATE)
    under_count: int = Field(json_schema_extra=_RATE)
    pushes: int = Field(
        description="Games that landed exactly on the line; excluded from rate.",
        json_schema_extra=_RATE,
    )
    sample_size: int = Field(
        description="Games counted in the rate (pushes excluded).", json_schema_extra=_RATE
    )
    rate: float | None = Field(
        default=None,
        description="over_count / sample_size. Historical frequency only.",
        json_schema_extra=_RATE,
    )
    ci_low: float | None = Field(
        default=None, description="Wilson 95% interval, lower bound.", json_schema_extra=_RATE
    )
    ci_high: float | None = Field(
        default=None, description="Wilson 95% interval, upper bound.", json_schema_extra=_RATE
    )


_MEAN = number("derived", "prop.averages")


class AveragesOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One set of averages per answer.")}

    window: float | None = Field(
        default=None, description="Mean over the returned game log.", json_schema_extra=_MEAN
    )
    season: float | None = Field(default=None, json_schema_extra=_MEAN)
    home: float | None = Field(default=None, json_schema_extra=_MEAN)
    away: float | None = Field(default=None, json_schema_extra=_MEAN)
    vs_opponent: float | None = Field(default=None, json_schema_extra=_MEAN)


# ------------------------------------------------------- trend stress test (F10)
_TREND = number("derived", "prop.trend_stress")


class TrendSampleOut(BaseModel):
    model_config = {"json_schema_extra": subjects(reason="One sample per member.")}

    over_count: int = Field(json_schema_extra=_TREND)
    sample_size: int = Field(
        description="Graded games (pushes excluded).", json_schema_extra=_TREND
    )
    rate: float | None = Field(
        default=None,
        description=(
            "over_count / sample_size; null with no graded game. Historical frequency only."
        ),
        json_schema_extra=_TREND,
    )


class TrendBaselineOut(TrendSampleOut):
    model_config = {"json_schema_extra": subjects(reason="One baseline per member.")}

    ci_low: float | None = Field(
        default=None, description="Wilson 95% interval, lower bound.", json_schema_extra=_TREND
    )
    ci_high: float | None = Field(
        default=None, description="Wilson 95% interval, upper bound.", json_schema_extra=_TREND
    )


class TrendLeaveOneOutOut(BaseModel):
    model_config = {"json_schema_extra": subjects("flag")}

    flag: bool | None = Field(
        default=None,
        description=(
            "Dropping any one game of the baseline (recent or older) changes the result "
            "materially; null with no graded recent game."
        ),
    )
    rate_low: float | None = Field(
        default=None,
        description=(
            "Lowest recent rate with one recent game dropped (one game fewer); null with one "
            "game or none."
        ),
        json_schema_extra=_TREND,
    )
    rate_high: float | None = Field(
        default=None,
        description="Highest recent rate with one recent game dropped (one game fewer).",
        json_schema_extra=_TREND,
    )
    baseline_rate_low: float | None = Field(
        default=None,
        description=(
            "Lowest baseline rate with any one game dropped (one game fewer); null with one "
            "game or none."
        ),
        json_schema_extra=_TREND,
    )
    baseline_rate_high: float | None = Field(
        default=None,
        description="Highest baseline rate with any one game dropped (one game fewer).",
        json_schema_extra=_TREND,
    )


class TrendOvertimeOut(BaseModel):
    model_config = {"json_schema_extra": subjects("reported", "flag")}

    reported: bool = Field(
        description="Every game of the baseline says whether it went past regulation."
    )
    unknown_games: int = Field(
        description="Games of the baseline whose provider does not say.", json_schema_extra=_TREND
    )
    recent_games: int | None = Field(
        default=None,
        description="Games past regulation in the recent selection; null when not reported.",
        json_schema_extra=_TREND,
    )
    baseline_games: int | None = Field(
        default=None,
        description="Games past regulation in the baseline; null when not reported.",
        json_schema_extra=_TREND,
    )
    recent: TrendSampleOut | None = Field(
        default=None,
        description="The recent selection without those games; null when not reported.",
    )
    baseline: TrendSampleOut | None = Field(
        default=None, description="The baseline without those games; null when not reported."
    )
    flag: bool | None = Field(
        default=None,
        description=(
            "Leaving out games past regulation changes the result materially; null when not "
            "reported or with no graded recent game."
        ),
    )


TrendVerdict = Literal[
    "no_games", "fragile_both", "fragile_loo", "fragile_ot", "holds_ot_unknown", "holds"
]


class TrendStressOut(CarrierModel):
    model_config = {"json_schema_extra": subjects("as_of", "same_games", "verdict")}

    as_of: datetime
    verdict: TrendVerdict = Field(
        description="Chosen from the two flags by prop.trend_stress; clients map it to text."
    )
    recent: TrendSampleOut = Field(description="The analyzer's own window and split.")
    baseline: TrendBaselineOut = Field(
        description="Every logged game in the same split (the provider's log)."
    )
    shared_games: int = Field(description="Graded games in both samples.", json_schema_extra=_TREND)
    same_games: bool = Field(description="The window covers the whole log: one sample, not two.")
    material_change: float = Field(
        description="A fraction: 0.1 is 10 percentage points.",
        json_schema_extra=number("setting", "prop.trend_stress"),
    )
    leave_one_out: TrendLeaveOneOutOut
    overtime: TrendOvertimeOut
    provenance: ProvenanceOut | None = None


class PlayerPropsOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One player and market per answer.")}

    player: PlayerOut
    market: str
    available_markets: list[str]
    window: PropWindow
    split: PropSplit
    next_event: EventSummaryOut | None = None
    opponent: TeamRef | None = None
    offers: list[PropOfferOut]
    consensus_line: float | None = Field(
        default=None, json_schema_extra=number("derived", "prop.consensus_line")
    )
    game_log: list[GameLogEntryOut]
    hit_rate: HitRateOut
    averages: AveragesOut
    caveat: str
    as_of: datetime
    data_mode: DataMode
    trend_stress: TrendStressOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "The trend stress test (F10), present only with `trend_stress=true` while the "
            "`trend_stress` flag is on and the caller is entitled."
        ),
    )
    provenance: ProvenanceOut | None = None


_BOARD_RATE = number("derived", "prop.board_hit_rate")


class PropBoardRowOut(CarrierModel):
    model_config = {"json_schema_extra": subjects(reason="One row per player and market.")}

    player: PlayerOut
    event: EventSummaryOut
    market: str
    consensus_line: float | None = Field(
        default=None, json_schema_extra=number("derived", "prop.consensus_line")
    )
    best_over: BestPriceOut | None = None
    best_under: BestPriceOut | None = None
    l10_hit_rate: float | None = Field(
        default=None,
        description="Share of the last 10 games over the consensus line. Not a prediction.",
        json_schema_extra=_BOARD_RATE,
    )
    l10_over_count: int = Field(json_schema_extra=_BOARD_RATE)
    l10_sample: int = Field(
        description="Games in the last-10 rate (pushes excluded).", json_schema_extra=_BOARD_RATE
    )
    provenance: ProvenanceOut | None = None


# --------------------------------------------------------------- value screen
_VALUE = "value.best_vs_consensus"


_STRESS = "value.consensus_stress"


class StressBookOut(BaseModel):
    """One book of a value row's comparison, and the comparison recomputed without it."""

    model_config = {
        "json_schema_extra": subjects(
            "sportsbook.key", "role", "last_updated", "best_book_without_key", "erases"
        )
    }

    sportsbook: SportsbookRef
    role: Literal["best", "consensus"] = Field(
        description=(
            "`best`: the book with the row's best price. `consensus`: one of the books whose "
            "mean makes the consensus."
        )
    )
    last_updated: datetime = Field(
        description="When this book last updated the quote, as the provider gave it."
    )
    age_seconds: int = Field(
        description="Whole seconds between `last_updated` and the stress test's `as_of`.",
        json_schema_extra=number("derived", _STRESS),
    )
    no_vig_probability: float = Field(
        description="This book's own multiplicative no-vig probability of the outcome.",
        json_schema_extra=number("derived", _STRESS),
    )
    best_book_without_key: str | None = Field(
        description=(
            "Without this book, the book with the best price; one of `books`. Null when no "
            "comparison remains (fewer than 2 other books)."
        )
    )
    consensus_without: float | None = Field(
        description=(
            "Without this book, the consensus probability. Null when no comparison remains."
        ),
        json_schema_extra=number("derived", _STRESS),
    )
    edge_without: float | None = Field(
        description=(
            "Without this book, the edge of the best price left. Null when no comparison "
            "remains. Not a forecast."
        ),
        json_schema_extra=number("derived", _STRESS),
    )
    erases: bool = Field(
        description=(
            "Without this book, the best price would no longer beat the consensus (no edge "
            "above 0, or no comparison left). Measured against 0, not against the request's "
            "`min_edge`."
        )
    )


class ConsensusStressOut(CarrierModel):
    """How much a value row's comparison leans on single books (F09)."""

    model_config = {
        "json_schema_extra": subjects("as_of", "thin_coverage", "one_book_erases", "fragile")
    }

    as_of: datetime = Field(
        description=(
            "The clock the ages are measured at: when the comparison was computed, up to 10 s "
            "before the screen's `as_of` while it is cached."
        )
    )
    books: list[StressBookOut] = Field(
        description="Every book in the comparison, the best book included, in provider order."
    )
    coverage_min_books: int = Field(
        description="A consensus of fewer books than this is thin.",
        json_schema_extra=number("setting", _STRESS),
    )
    thin_coverage: bool = Field(
        description="Fewer than `coverage_min_books` books feed the consensus."
    )
    one_book_erases: bool = Field(description="At least one book has `erases`.")
    fragile: bool = Field(
        description=(
            "`thin_coverage` or `one_book_erases`. A sturdy comparison is still not a prediction."
        )
    )
    provenance: ProvenanceOut | None = None


class ValueRowOut(CarrierModel):
    model_config = {"json_schema_extra": subjects("sportsbook.key", "outcome_key")}

    event: EventSummaryOut
    market: EventMarket
    outcome_key: str
    outcome_name: str
    line: float | None = Field(
        default=None,
        description="The line this outcome is quoted at (spread and total).",
        json_schema_extra=number("quoted", _VALUE),
    )
    best_price: PriceOut = Field(
        description="Best open, non-stale price for the outcome.",
        json_schema_extra=number("derived", _VALUE),
    )
    best_price_dollars: DollarsOut | None = dollars_field("best_price", "dollars.value_row")
    sportsbook: SportsbookRef = Field(description="The sportsbook offering that price.")
    consensus_probability: float = Field(
        description=(
            "Mean no-vig probability of the outcome over the other books at the same line. "
            "The sportsbook with the best price is not part of it."
        ),
        json_schema_extra=number("derived", _VALUE),
    )
    books_in_consensus: int = Field(
        description="Books in that mean (at least 2).", json_schema_extra=number("derived", _VALUE)
    )
    edge: float = Field(
        description=(
            "Expected value per 1 unit staked at the best price if the consensus "
            "probability were the true probability, as a fraction. Not a forecast."
        ),
        json_schema_extra=number("derived", _VALUE),
    )
    breakeven_probability: float = Field(
        description="1 / decimal price: the probability at which the best price has zero EV.",
        json_schema_extra=number("derived", _VALUE),
    )
    last_updated: datetime | None = Field(
        default=None, description="When the sportsbook last updated the best price."
    )
    stale_after_seconds: int = Field(
        description="A quote older than this is stale and is not on this screen.",
        json_schema_extra=number("setting", _VALUE),
    )
    stress: ConsensusStressOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Only with `stress=true` while the `consensus_stress` flag is on: every book in "
            "this row's comparison, each quote's age, and the comparison recomputed with each "
            "book removed in turn. Absent otherwise."
        ),
    )
    provenance: ProvenanceOut | None = None


class ValueScreenOut(BaseModel):
    rows: list[ValueRowOut] = Field(description="Largest edge first.")
    min_edge: float = Field(
        json_schema_extra=number("echo", reason="The request's `min_edge`, returned unchanged.")
    )
    as_of: datetime
    data_mode: DataMode
    method: str = Field(description="How the numbers are computed.")
    caveat: str = Field(description="What this screen does not tell you.")
