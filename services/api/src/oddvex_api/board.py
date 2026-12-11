"""Read models built from provider data: odds comparison, line history, prop research.

This is the only place where provider records are combined with the quant
library. Every number shown to a client comes from here (and therefore from
``quant``), never from the HTTP layer or the assistant.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, NamedTuple

from .api.schemas import (
    AveragesOut,
    BestMoneylineOut,
    BestOutcomeOut,
    BookHoldOut,
    BookOddsOut,
    ConsensusOut,
    ConsensusOutcomeOut,
    ConsensusStressOut,
    EventDetailOut,
    EventOddsOut,
    EventSummaryOut,
    GameLogEntryOut,
    HitRateOut,
    LeagueOut,
    LineHistoryOut,
    LinePointOut,
    LineSeriesOut,
    OddsOutcomeOut,
    PlayerDetailOut,
    PlayerOut,
    PlayerPropsOut,
    PropBoardRowOut,
    PropOfferOut,
    ScoreOut,
    SportsbookOut,
    StressBookOut,
    TrendBaselineOut,
    TrendLeaveOneOutOut,
    TrendOvertimeOut,
    TrendSampleOut,
    TrendStressOut,
    ValueRowOut,
    ValueScreenOut,
)
from .cache import Cache, cache_key, cached
from .config import Settings
from .dollar_view.view import DOLLARS_OFF, DollarView
from .errors import ApiError
from .provenance import codecs
from .provenance.collector import NO_PROVENANCE, Calc, Out, Provenance, ProvenanceIncomplete
from .provenance.replay import plain, same
from .providers import (
    Event,
    GameLogEntry,
    OddsSnapshot,
    Player,
    SportsDataProvider,
    Team,
)
from .quant import market as _market
from .quant.market import consensus_line
from .quant.props import BOARD_WINDOW, select_games
from .quant.value import MIN_CONSENSUS_BOOKS
from .schemas import BestPriceOut, DollarsOut, PriceOut, SportsbookRef, TeamRef
from .suppression.verdict import (
    HEADER,
    NOT_SUPPRESSED,
    SUPPRESSED_CODE,
    SUPPRESSED_MESSAGE,
    Verdict,
)
from .suppression.withheld import NoCache, WithheldMarket

logger = logging.getLogger("oddvex.board")

HIT_RATE_CAVEAT = (
    "Hit rate is a historical frequency over a small sample, shown with a 95% Wilson "
    "interval. It describes what already happened and is not a prediction or a "
    "probability of a future result."
)
SYNTHETIC_NOTICE = (
    "All teams, players, sportsbooks, odds and statistics shown are synthetic sample "
    "data generated for demonstration. They do not describe real games or real prices."
)

VALUE_METHOD = (
    "For each outcome of an upcoming event, the best open, non-stale price is compared with "
    "the mean no-vig probability of the other open, non-stale sportsbooks quoting the same "
    "line. The sportsbook with the best price is left out of that consensus, and at least "
    f"{MIN_CONSENSUS_BOOKS} other sportsbooks are required. Edge is the expected value per "
    "1 unit staked at the best price if the consensus probability were the true probability. "
    "Events in progress are not listed: their prices move with the score, so quotes taken "
    "moments apart are not comparable."
)
VALUE_CAVEAT = (
    "A price above the consensus is not proof of an edge. The consensus can be wrong, "
    "limits and availability vary by sportsbook, and prices move. This compares prices; "
    "it is not a prediction."
)
_VALUE_MARKETS = ("moneyline", "spread", "total")

_HIT_RATE_OUTPUTS = (
    "over_count",
    "under_count",
    "pushes",
    "sample_size",
    "rate",
    "ci_low",
    "ci_high",
)
_AVERAGE_OUTPUTS = ("window", "season", "home", "away", "vs_opponent")
#: ``prop.trend_stress`` output -> its path in ``TrendStressOut`` (F10). ``line`` is not
#: shown: it is checked against the hit rate's line beside it.
_TREND_PATHS = {
    "as_of": "as_of",
    "verdict": "verdict",
    "recent_over_count": "recent.over_count",
    "recent_sample_size": "recent.sample_size",
    "recent_rate": "recent.rate",
    "baseline_over_count": "baseline.over_count",
    "baseline_sample_size": "baseline.sample_size",
    "baseline_rate": "baseline.rate",
    "baseline_ci_low": "baseline.ci_low",
    "baseline_ci_high": "baseline.ci_high",
    "shared_games": "shared_games",
    "same_games": "same_games",
    "material_change": "material_change",
    "loo_flag": "leave_one_out.flag",
    "loo_rate_low": "leave_one_out.rate_low",
    "loo_rate_high": "leave_one_out.rate_high",
    "loo_baseline_rate_low": "leave_one_out.baseline_rate_low",
    "loo_baseline_rate_high": "leave_one_out.baseline_rate_high",
    "ot_reported": "overtime.reported",
    "ot_unknown_games": "overtime.unknown_games",
    "ot_recent_games": "overtime.recent_games",
    "ot_baseline_games": "overtime.baseline_games",
    "ot_recent_over_count": "overtime.recent.over_count",
    "ot_recent_sample_size": "overtime.recent.sample_size",
    "ot_recent_rate": "overtime.recent.rate",
    "ot_baseline_over_count": "overtime.baseline.over_count",
    "ot_baseline_sample_size": "overtime.baseline.sample_size",
    "ot_baseline_rate": "overtime.baseline.rate",
    "ot_flag": "overtime.flag",
}
_BOARD_WINDOW = BOARD_WINDOW
_GAME_LOG_TTL_SECONDS = 30.0
_BOARD_TTL_SECONDS = 10.0


#: One book's quote: (snapshot, API status, is stale, decimal price per outcome).
type _QuoteRow = tuple[OddsSnapshot, str, bool, list[Decimal]]
#: The public name of :data:`_QuoteRow`, returned by :meth:`Board.quote_rows`.
type QuoteRow = _QuoteRow
#: Best price for one outcome: (decimal price, sportsbook id, line).
type _Best = tuple[Decimal, str, float | None]


@dataclass(frozen=True)
class BestQuote:
    """The best available price for one outcome and where it is offered."""

    price: Decimal
    sportsbook: SportsbookRef
    line: float | None = None


class _ValueRead(NamedTuple):
    """One event market as the value screen read it from the provider."""

    event: Event
    market: str
    snaps: list[OddsSnapshot]
    quotes: list[list[Any]]
    clock: dict[str, Any]


def _value_args(read: _ValueRead, candidate: tuple[float | None, str, str]) -> dict[str, Any]:
    """The arguments of ``value.best_vs_consensus`` for one candidate of one read."""
    line, keys, outcome = candidate
    return {
        "quotes": read.quotes,
        "clock": read.clock,
        "market": read.market,
        "line": line,
        "keys": keys,
        "outcome": outcome,
    }


def _value_order(
    edge: float, start_time: datetime, event_id: str, market: str, outcome_key: str
) -> tuple[Any, ...]:
    """The order of the value screen: largest edge first."""
    return (-edge, start_time, event_id, market, outcome_key)


def _dollars(restated: Out | None, output: str, *index: int) -> DollarsOut | None:
    """The Dollar View member at ``output`` (and list positions ``index``) of a
    ``dollars.*`` call, or ``None`` when the answer has no dollars (F06). Every builder
    passes it in the same constructor call as the price it restates."""
    if restated is None:
        return None
    value: Any = restated[output]
    for position in index:
        value = value[position]
    return DollarsOut(**value) if value is not None else None


class Board:
    """Per-request facade over a :class:`SportsDataProvider`.

    ``viewer`` is the suppression hook's verdict for whoever the answer is for (P0.6).
    For a suppressed viewer the Board reads the provider through
    :class:`~oddvex_api.suppression.withheld.WithheldMarket` (no book prices, no line
    history, no prop offers) and uses no shared cache, so everything it builds is what a
    provider with no market would give; :meth:`best_price` and
    :meth:`consensus_outcome_line`, which exist to act on a current price or line, refuse
    with ``409 suppressed``. The default (not suppressed) is the Board as it always was:
    the worker, the seeds, the account export and the snapshot archive use it.

    ``now`` is the request's instant when the caller already has one (the viewer's
    verdict was taken at it); otherwise the provider's clock is read. A recording
    provenance collector's own instant (P0.2) takes precedence over both, because every
    clock the Board records must be the collector's.
    """

    def __init__(
        self,
        provider: SportsDataProvider,
        settings: Settings,
        cache: Cache,
        prov: Provenance = NO_PROVENANCE,
        *,
        viewer: Verdict = NOT_SUPPRESSED,
        now: datetime | None = None,
        dollars: DollarView = DOLLARS_OFF,
    ) -> None:
        self.viewer = viewer
        #: Dollar View (F06): when on, every price this Board builds carries its
        #: restatement per $100, built in the same constructor call from the same inputs.
        #: Off by default, so the worker, seeds, archive and export build what they did.
        self.dollars = dollars
        if viewer.suppressed:
            provider, cache = WithheldMarket(provider), NoCache()
        self.provider = provider
        self.settings = settings
        self.cache = cache
        #: The request's provenance collector (P0.2), or ``NO_PROVENANCE``: then every
        #: number is computed by the same methods and nothing is recorded.
        self.prov = prov
        #: A recording collector's instant wins: every clock the Board records must be the
        #: collector's (P0.2). Otherwise the request's instant, otherwise the provider's.
        if prov.now is not None:
            now = prov.now
        elif now is None:
            now = provider.now()
        self.now: datetime = now
        self._books = {
            b.id: SportsbookRef(key=b.key, name=b.name) for b in provider.list_sportsbooks()
        }
        self._summaries: dict[str, EventSummaryOut] = {}

    # ------------------------------------------------------------ references
    def _sportsbooks(self) -> list[SportsbookOut]:
        return [SportsbookOut(key=b.key, name=b.name) for b in self.provider.list_sportsbooks()]

    def sportsbooks(self) -> list[SportsbookOut]:
        return self._sportsbooks()

    def leagues(self) -> list[LeagueOut]:
        return [
            LeagueOut(
                key=league.key,  # type: ignore[arg-type]
                name=league.name,
                sport=league.sport,
                has_draw=league.has_draw,
                markets=league.markets,  # type: ignore[arg-type]
                prop_markets=league.prop_markets,
            )
            for league in self.provider.list_leagues()
        ]

    def book_ref(self, sportsbook_id: str) -> SportsbookRef:
        return self._books.get(sportsbook_id) or SportsbookRef(
            key=sportsbook_id, name=sportsbook_id
        )

    def team_ref(self, team_id: str) -> TeamRef:
        team: Team | None = self.provider.get_team(team_id)
        if team is None:
            return TeamRef(id=team_id, name=team_id, abbreviation=team_id[:3].upper())
        return TeamRef(id=team.id, name=team.name, abbreviation=team.abbreviation)

    def refuse_if_suppressed(self) -> None:
        """``409 suppressed`` (with the header) when the viewer is suppressed: for an
        action that would read a current price or line and return it."""
        if self.viewer.suppressed:
            raise ApiError(
                409,
                SUPPRESSED_CODE,
                SUPPRESSED_MESSAGE,
                headers={HEADER: self.viewer.source or "user"},
            )

    def _dollar_key(self) -> tuple[str, ...]:
        """The last part of a cache key of a builder whose rows carry dollars (F06): a
        cached answer without dollars is never served to a dollar request, nor the reverse,
        and the keys used without dollars are the ones used before F06."""
        return ("dollars",) if self.dollars.on else ()

    # -------------------------------------------------------------- freshness
    def freshness_status(self, event: Event) -> str:
        """The event status whose stale threshold applies to the event's quotes: the
        event's own status. The snapshot archive's board (``archive/view.py``) overrides
        it for an archived event whose start time had passed at T."""
        return event.status

    def stale_after_seconds(self, event_status: str) -> int:
        if event_status == "live":
            return self.settings.stale_live_seconds
        return self.settings.stale_pregame_seconds

    def clock(self, event: Event) -> dict[str, Any]:
        """The ``clock`` input of the methods that judge staleness for ``event``."""
        status = self.freshness_status(event)
        return {
            "now": codecs.iso(self.now),
            "threshold_status": status,
            "stale_after_seconds": self.stale_after_seconds(status),
            "score_updated_at": codecs.iso(event.score_updated_at),
        }

    def is_stale(
        self,
        last_updated: datetime | None,
        event_status: str,
        score_updated_at: datetime | None = None,
    ) -> bool:
        """Whether a quote may not be compared with other quotes or counted in a consensus
        (``quant.market.is_stale``): no timestamp, a timestamp further in the future than a
        small clock-skew allowance, older than the threshold for the event's status, or, for
        a live event, made before the score last changed."""
        return _market.is_stale(
            codecs.iso(last_updated),
            {
                "now": codecs.iso(self.now),
                "threshold_status": event_status,
                "stale_after_seconds": self.stale_after_seconds(event_status),
                "score_updated_at": codecs.iso(score_updated_at),
            },
        )

    @staticmethod
    def _api_status(provider_status: str) -> str:
        """Provider 'closed' (market no longer offered) is reported as 'unavailable'."""
        return _market.api_status(provider_status)

    # ----------------------------------------------------------------- events
    def _side(
        self, out: dict[str, Any], side: str, dollars: DollarsOut | None = None
    ) -> BestPriceOut | None:
        price = out[side]
        if price is None:
            return None
        return BestPriceOut(
            price=PriceOut(**price),
            sportsbook=self.book_ref(out[f"{side}_book"]),
            dollars=dollars,
        )

    def event_summary(self, event: Event) -> EventSummaryOut:
        hit = self._summaries.get(event.id)
        if hit is not None:
            return hit
        c = self.prov.carrier()
        state = codecs.event(event)
        score = c.calc(
            "event.score", event=state, bind={"score.home": "home", "score.away": "away"}
        )
        # A final event shows no best moneyline, and the method reads no quotes for one,
        # so none are fetched (or recorded), as before this item.
        best_quotes = (
            []
            if event.status == "final"
            else codecs.quotes(self.provider.get_odds(event.id, "moneyline"))
        )
        clock = self.clock(event)
        best = c.calc(
            "odds.best_moneyline",
            event=state,
            quotes=best_quotes,
            clock=clock,
            bind={
                f"best_moneyline.{side}.{leaf}": side + suffix
                for side in ("home", "away", "draw")
                for leaf, suffix in (("price", ""), ("sportsbook.key", "_book"))
            },
        )
        restated = (
            c.calc(
                "dollars.best_moneyline",
                event=state,
                quotes=best_quotes,
                clock=clock,
                bind={f"best_moneyline.{side}.dollars": side for side in ("home", "away", "draw")},
            )
            if self.dollars.on
            else None
        )
        sides = {
            side: self._side(best, side, _dollars(restated, side))
            for side in ("home", "away", "draw")
        }
        summary = EventSummaryOut(
            id=event.id,
            league=event.league,  # type: ignore[arg-type]
            home_team=self.team_ref(event.home_team_id),
            away_team=self.team_ref(event.away_team_id),
            start_time=event.start_time,
            status=event.status,
            score=(
                ScoreOut(home=score["home"], away=score["away"])
                if score["home"] is not None
                else None
            ),
            status_detail=event.period_text,
            best_moneyline=(
                BestMoneylineOut(**sides) if any(v is not None for v in sides.values()) else None
            ),
        )
        c.seal(summary)
        self._summaries[event.id] = summary
        return summary

    def event_detail(self, event: Event) -> EventDetailOut:
        league = next(lg for lg in self.provider.list_leagues() if lg.key == event.league)
        players = [
            self.player_out(p)
            for team_id in (event.home_team_id, event.away_team_id)
            for p in self.provider.list_players(team_id=team_id)
        ]
        return EventDetailOut(
            **self.event_summary(event).model_dump(),
            league_name=league.name,
            has_draw=league.has_draw,
            available_markets=event.markets,  # type: ignore[arg-type]
            players=players,
            as_of=self.now,
            data_mode=self.provider.data_mode,  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------- odds
    def _quote_rows(self, event: Event, market_key: str) -> list[_QuoteRow]:
        """Every book's quote with its API status, staleness and decimal prices."""
        snaps = self.provider.get_odds(event.id, market_key)
        judged = _market.rows_of(codecs.quotes(snaps), self.clock(event))
        return [
            (snap, r.status, r.stale, list(r.prices)) for snap, r in zip(snaps, judged, strict=True)
        ]

    def quote_rows(self, event: Event, market: str) -> list[QuoteRow]:
        """Every book's quote for one market: (snapshot, API status, is stale, decimal price
        per outcome), judged exactly as :meth:`event_odds` and :meth:`best_price` judge it."""
        return self._quote_rows(event, market)

    def best_price(
        self,
        event: Event,
        market: str,
        outcome_key: str,
        line: float | None = None,
        books: Collection[str] | None = None,
    ) -> BestQuote | None:
        """Best open, non-stale price for one outcome, or ``None`` when no book offers it.

        The same rows and the same comparison as :meth:`event_odds`. The only difference
        is which books are compared for spread and total: the ones quoting ``line`` for
        this outcome instead of the ones on the consensus line. ``books``, when given,
        keeps only those sportsbook ids (the user's books); ``None`` compares every book.
        Refuses (``409 suppressed``) for a suppressed viewer.
        """
        self.refuse_if_suppressed()
        found = _market.best_quote(
            codecs.quotes(self.provider.get_odds(event.id, market)),
            self.clock(event),
            market,
            outcome_key,
            line,
            list(books) if books is not None else None,
        )
        if found is None:
            return None
        price, book, best_line = found
        return BestQuote(price=price, sportsbook=self.book_ref(book), line=best_line)

    def consensus_outcome_line(self, event: Event, market: str, outcome_key: str) -> float | None:
        """The consensus line as quoted for ``outcome_key`` (the away spread is the home
        spread negated). ``None`` for moneyline or when no usable book quotes the market.
        Refuses (``409 suppressed``) for a suppressed viewer."""
        self.refuse_if_suppressed()
        if market == "moneyline":
            return None
        return _market.consensus_outcome_line(
            codecs.quotes(self.provider.get_odds(event.id, market)),
            self.clock(event),
            market,
            outcome_key,
        )

    def event_odds(self, event: Event, market: str) -> EventOddsOut:
        snaps = self.provider.get_odds(event.id, market)
        quotes = codecs.quotes(snaps)
        clock = self.clock(event)
        c = self.prov.carrier()
        stale = c.calc(
            "odds.stale_after", clock=clock, bind={"stale_after_seconds": "stale_after_seconds"}
        )
        rows = c.calc(
            "odds.book_rows",
            quotes=quotes,
            clock=clock,
            market=market,
            bind={
                "books[*].sportsbook.key": "book_keys",
                "books[*].is_stale": "stale",
                "books[*].outcomes[*].key": "outcome_keys",
                "books[*].outcomes[*].is_best": "is_best",
                "books[*].outcomes[*].line": "lines",
                "books[*].outcomes[*].price": "prices",
            },
        )
        line = c.calc(
            "odds.consensus_line",
            quotes=quotes,
            clock=clock,
            market=market,
            bind={"consensus.line": "line"},
        )
        consensus = c.calc(
            "odds.consensus_probability",
            quotes=quotes,
            clock=clock,
            market=market,
            bind={
                "consensus.books_used": "books_used",
                "consensus.outcomes[*].key": "outcome_keys",
                "consensus.outcomes[*].no_vig_probability": "probabilities",
            },
        )
        holds = c.calc(
            "odds.hold",
            quotes=quotes,
            bind={"holds[*].sportsbook_key": "book_keys", "holds[*].hold": "holds"},
        )
        best = c.calc(
            "odds.best_prices",
            quotes=quotes,
            clock=clock,
            market=market,
            bind={
                "best[*].outcome_key": "outcome_keys",
                "best[*].sportsbook_key": "book_keys",
                "best[*].price": "prices",
                "best[*].line": "lines",
            },
        )
        restated = (
            c.calc(
                "dollars.book_rows",
                quotes=quotes,
                clock=clock,
                market=market,
                bind={
                    "books[*].outcomes[*].dollars": "rows",
                    "consensus.outcomes[*].fair_dollars": "consensus",
                    "best[*].dollars": "best",
                },
            )
            if self.dollars.on
            else None
        )
        # Outcome names are the provider's labels of the keys: the first compared book's.
        names: dict[str, str] = {}
        for index in _market.comparable_books(quotes, clock, market):
            for outcome in snaps[index].outcomes:
                names.setdefault(outcome.key, outcome.name)
        books: list[BookOddsOut] = []
        for i, snap in enumerate(snaps):
            status = self._api_status(snap.status)
            books.append(
                BookOddsOut(
                    sportsbook=self.book_ref(snap.sportsbook_id),
                    status=status,  # type: ignore[arg-type]
                    last_updated=snap.last_updated if status != "unavailable" else None,
                    is_stale=rows["stale"][i],
                    outcomes=[
                        OddsOutcomeOut(
                            key=key,
                            name=outcome.name,
                            line=rows["lines"][i][j],
                            price=PriceOut(**rows["prices"][i][j]),
                            is_best=rows["is_best"][i][j],
                            dollars=_dollars(restated, "rows", i, j),
                        )
                        for j, (key, outcome) in enumerate(
                            zip(rows["outcome_keys"][i], snap.outcomes, strict=False)
                        )
                    ],
                )
            )
        model = EventOddsOut(
            event=self.event_summary(event),
            market=market,  # type: ignore[arg-type]
            as_of=self.now,
            data_mode=self.provider.data_mode,  # type: ignore[arg-type]
            stale_after_seconds=stale["stale_after_seconds"],
            books=books,
            consensus=ConsensusOut(
                outcomes=[
                    ConsensusOutcomeOut(
                        key=key,
                        name=names[key],
                        no_vig_probability=probability,
                        fair_dollars=_dollars(restated, "consensus", k),
                    )
                    for k, (key, probability) in enumerate(
                        zip(consensus["outcome_keys"], consensus["probabilities"], strict=True)
                    )
                ],
                books_used=consensus["books_used"],
                line=line["line"],
            ),
            holds=[
                BookHoldOut(sportsbook_key=key, hold=value)
                for key, value in zip(holds["book_keys"], holds["holds"], strict=True)
            ],
            best=[
                BestOutcomeOut(
                    outcome_key=key,
                    sportsbook_key=book,
                    price=PriceOut(**price),
                    line=best_line,
                    dollars=_dollars(restated, "best", k),
                )
                for k, (key, book, price, best_line) in enumerate(
                    zip(
                        best["outcome_keys"],
                        best["book_keys"],
                        best["prices"],
                        best["lines"],
                        strict=True,
                    )
                )
            ],
        )
        return c.seal(model)

    # ----------------------------------------------------------- value screen
    def value_screen(
        self,
        league: str | None,
        market: str | None,
        min_edge: float,
        limit: int,
        *,
        stress: bool = False,
    ) -> ValueScreenOut:
        """``None`` means no filter. A league the provider does not have or a market that
        is not an event market matches nothing: no rows, and nothing is cached for it.
        With provenance the rows are built in the request: no cache is read or written.
        The provider is read once (:meth:`_value_reads`); every candidate's numbers are
        worked out from that read without recording, the rows that pass ``min_edge`` and
        ``limit`` are chosen, and only those are recorded and sealed, on the same quotes.
        A narrow request charges the budget for the rows it returns and no others, and no
        second read of the provider can disagree with the first.

        ``stress`` (F09) gives each row its stress test, from the same read and candidate
        (:meth:`_value_row`); cached rows with it are kept under their own key."""
        rows: list[ValueRowOut] = []
        known_league = league is None or league in {lg.key for lg in self.provider.list_leagues()}
        if known_league and (market is None or market in _VALUE_MARKETS):
            if self.prov.enabled:
                rows = self._value_rows_recorded(league, market, min_edge, limit, stress)
            else:
                key = (
                    cache_key("value", league, market, *self._dollar_key(), "stress")
                    if stress
                    else cache_key("value", league, market, *self._dollar_key())
                )
                rows = cached(
                    self.cache,
                    key,
                    _BOARD_TTL_SECONDS,
                    lambda: self._value_rows(league, market, stress),
                )
        return ValueScreenOut(
            rows=[row for row in rows if row.edge >= min_edge][:limit],
            min_edge=min_edge,
            as_of=self.now,
            data_mode=self.provider.data_mode,  # type: ignore[arg-type]
            method=VALUE_METHOD,
            caveat=VALUE_CAVEAT,
        )

    def _value_reads(self, league: str | None, market: str | None) -> Iterator[_ValueRead]:
        """The one read of the provider behind a value screen: each upcoming event's
        quotes in each value market it has.

        Live events are left out. In play each book's price follows the score, so two quotes
        taken moments apart can differ by a whole score change, and that difference would
        be listed as an edge.
        """
        markets = [market] if market else list(_VALUE_MARKETS)
        for event in self.provider.list_events(league=league):
            if event.status != "upcoming":
                continue
            for event_market in markets:
                if event_market not in event.markets:
                    continue
                yield self._value_read(event, event_market)

    def _value_read(self, event: Event, market: str) -> _ValueRead:
        """One read of one event market's quotes."""
        snaps = self.provider.get_odds(event.id, market)
        return _ValueRead(event, market, snaps, codecs.quotes(snaps), self.clock(event))

    def _event_value_rows(self, event: Event, market: str) -> list[ValueRowOut]:
        """The value rows of one event market, from one read of its quotes, unsorted."""
        return self._read_value_rows(self._value_read(event, market))

    def _read_value_rows(self, read: _ValueRead, stress: bool = False) -> list[ValueRowOut]:
        return [
            self._value_row(self.prov.carrier(), read, candidate, stress=stress)
            for candidate in _market.value_candidates(read.quotes, read.clock, read.market)
        ]

    def _value_rows(
        self, league: str | None, market: str | None, stress: bool = False
    ) -> list[ValueRowOut]:
        """Every outcome of an upcoming event whose best price beats the consensus of the
        other books, largest edge first. The same usable quotes as :meth:`event_odds` and
        :meth:`best_price`."""
        rows = [
            row
            for read in self._value_reads(league, market)
            for row in self._read_value_rows(read, stress)
        ]
        rows.sort(
            key=lambda r: _value_order(
                r.edge, r.event.start_time, r.event.id, r.market, r.outcome_key
            )
        )
        return rows

    def _value_rows_recorded(
        self,
        league: str | None,
        market: str | None,
        min_edge: float,
        limit: int,
        stress: bool = False,
    ) -> list[ValueRowOut]:
        """The rows :meth:`_value_rows` would return that pass ``min_edge`` and ``limit``,
        each with its provenance, from one read of the provider. A candidate's numbers are
        first worked out without recording; only the chosen rows are run again with a
        carrier, on the same quotes, and sealed (and so charged)."""
        unrecorded = NO_PROVENANCE.carrier()
        chosen: list[tuple[tuple[Any, ...], _ValueRead, tuple[float | None, str, str], Out]] = []
        for read in self._value_reads(league, market):
            for candidate in _market.value_candidates(read.quotes, read.clock, read.market):
                found = unrecorded.calc("value.best_vs_consensus", **_value_args(read, candidate))
                if found["edge"] < min_edge:
                    continue
                order = _value_order(
                    found["edge"],
                    read.event.start_time,
                    read.event.id,
                    read.market,
                    found["outcome_key"],
                )
                chosen.append((order, read, candidate, found))
        chosen.sort(key=lambda item: item[0])
        rows: list[ValueRowOut] = []
        for _order, read, candidate, found in chosen[:limit]:
            row = self._value_row(
                self.prov.carrier(), read, candidate, expected=found, stress=stress
            )
            rows.append(row)
        return rows

    def _value_row(
        self,
        c: Calc,
        read: _ValueRead,
        candidate: tuple[float | None, str, str],
        expected: Out | None = None,
        *,
        stress: bool = False,
    ) -> ValueRowOut:
        """One value row from one read. ``expected`` is the same call's outputs worked out
        without recording; the methods are pure, so a difference cannot happen on one read,
        and is refused rather than returned.

        The only place a value row, and its stress test (F09, ``stress``), are built: both
        from this one read and candidate, so they cannot describe different quotes."""
        found = c.calc(
            "value.best_vs_consensus",
            **_value_args(read, candidate),
            bind={
                "sportsbook.key": "book_key",
                "outcome_key": "outcome_key",
                "line": "line",
                "best_price": "best_price",
                "consensus_probability": "consensus_probability",
                "books_in_consensus": "books_in_consensus",
                "edge": "edge",
                "breakeven_probability": "breakeven_probability",
                "stale_after_seconds": "stale_after_seconds",
            },
        )
        if expected is not None and not same(plain(found), plain(expected)):
            raise ProvenanceIncomplete("rows", "a value row differs when recorded")
        restated = (
            c.calc(
                "dollars.value_row",
                **_value_args(read, candidate),
                bind={"best_price_dollars": "best_price"},
            )
            if self.dollars.on
            else None
        )
        snap = {s.sportsbook_id: s for s in read.snaps}[found["book_key"]]
        outcome = next(o for o in snap.outcomes if o.key == candidate[2])
        stressed = self._value_stress(read, candidate, found) if stress else None
        return c.seal(
            ValueRowOut(
                event=self.event_summary(read.event),
                market=read.market,  # type: ignore[arg-type]
                outcome_key=found["outcome_key"],
                outcome_name=outcome.name,
                line=found["line"],
                best_price=PriceOut(**found["best_price"]),
                best_price_dollars=_dollars(restated, "best_price"),
                sportsbook=self.book_ref(found["book_key"]),
                consensus_probability=found["consensus_probability"],
                books_in_consensus=found["books_in_consensus"],
                edge=found["edge"],
                breakeven_probability=found["breakeven_probability"],
                last_updated=snap.last_updated,
                stale_after_seconds=found["stale_after_seconds"],
                stress=stressed,
            )
        )

    def _value_stress(
        self, read: _ValueRead, candidate: tuple[float | None, str, str], found: Out
    ) -> ConsensusStressOut:
        """The stress test of one value row (F09), on the row's own read and candidate,
        with its own carrier. Refused (500 ``consensus_stress_incomplete``) unless it names
        the row's best book exactly once and one more book than the row's consensus."""
        s = self.prov.carrier()
        out = s.calc(
            "value.consensus_stress",
            **_value_args(read, candidate),
            bind={
                "as_of": "as_of",
                "books[*].sportsbook.key": "book_keys",
                "books[*].role": "roles",
                "books[*].last_updated": "last_updated",
                "books[*].age_seconds": "age_seconds",
                "books[*].no_vig_probability": "no_vig_probabilities",
                "books[*].best_book_without_key": "best_without_keys",
                "books[*].consensus_without": "consensus_without",
                "books[*].edge_without": "edge_without",
                "books[*].erases": "erases",
                "coverage_min_books": "coverage_min_books",
                "thin_coverage": "thin_coverage",
                "one_book_erases": "one_book_erases",
                "fragile": "fragile",
            },
        )
        bests = [i for i, role in enumerate(out["roles"]) if role == "best"]
        if not (
            out["best_book_key"] == found["book_key"]
            and len(bests) == 1
            and out["book_keys"][bests[0]] == found["book_key"]
            and len(out["book_keys"]) == found["books_in_consensus"] + 1
        ):
            logger.error(
                "consensus_stress_incomplete",
                extra={"event_id": read.event.id, "market": read.market},
            )
            raise ApiError(
                500,
                "consensus_stress_incomplete",
                "The stress test of this answer could not be verified, so none is given.",
            )
        return s.seal(
            ConsensusStressOut(
                as_of=out["as_of"],
                books=[
                    StressBookOut(
                        sportsbook=self.book_ref(key),
                        role=role,
                        last_updated=stamp,
                        age_seconds=age,
                        no_vig_probability=fair,
                        best_book_without_key=best_without,
                        consensus_without=consensus_without,
                        edge_without=edge_without,
                        erases=erases,
                    )
                    for (
                        key,
                        role,
                        stamp,
                        age,
                        fair,
                        best_without,
                        consensus_without,
                        edge_without,
                        erases,
                    ) in zip(
                        out["book_keys"],
                        out["roles"],
                        out["last_updated"],
                        out["age_seconds"],
                        out["no_vig_probabilities"],
                        out["best_without_keys"],
                        out["consensus_without"],
                        out["edge_without"],
                        out["erases"],
                        strict=True,
                    )
                ],
                coverage_min_books=out["coverage_min_books"],
                thin_coverage=out["thin_coverage"],
                one_book_erases=out["one_book_erases"],
                fragile=out["fragile"],
            )
        )

    def line_history(self, event: Event, market: str) -> LineHistoryOut:
        found = self.provider.get_line_history(event.id, market)
        c = self.prov.carrier()
        points = c.calc(
            "history.points",
            series=codecs.series(found),
            bind={
                "series[*].sportsbook.key": "book_keys",
                "series[*].outcome_key": "outcome_keys",
                "series[*].points[*].timestamp": "timestamps",
                "series[*].points[*].line": "lines",
                "series[*].points[*].price": "prices",
            },
        )
        series = [
            LineSeriesOut(
                sportsbook=self.book_ref(s.sportsbook_id),
                outcome_key=points["outcome_keys"][i],
                outcome_name=s.outcome_name,
                points=[
                    LinePointOut(
                        timestamp=p.timestamp,
                        line=points["lines"][i][j],
                        price=PriceOut(**points["prices"][i][j]),
                    )
                    for j, p in enumerate(s.points)
                ],
            )
            for i, s in enumerate(found)
        ]
        return c.seal(
            LineHistoryOut(
                event=self.event_summary(event),
                market=market,  # type: ignore[arg-type]
                as_of=self.now,
                data_mode=self.provider.data_mode,  # type: ignore[arg-type]
                series=series,
            )
        )

    # ---------------------------------------------------------------- players
    def player_out(self, player: Player) -> PlayerOut:
        return PlayerOut(
            id=player.id,
            name=player.name,
            league=player.league,  # type: ignore[arg-type]
            team=self.team_ref(player.team_id),
            position=player.position,
            jersey_number=player.jersey_number,
            prop_markets=player.prop_markets,
        )

    def _next_event(self, player: Player) -> tuple[Event | None, TeamRef | None]:
        event = self.provider.next_event_for_team(player.team_id)
        if event is None:
            return None, None
        opponent_id = (
            event.away_team_id if event.home_team_id == player.team_id else event.home_team_id
        )
        return event, self.team_ref(opponent_id)

    def player_detail(self, player: Player) -> PlayerDetailOut:
        event, opponent = self._next_event(player)
        return PlayerDetailOut(
            **self.player_out(player).model_dump(),
            next_event=self.event_summary(event) if event else None,
            opponent=opponent,
            as_of=self.now,
            data_mode=self.provider.data_mode,  # type: ignore[arg-type]
        )

    def _game_log(self, player_id: str) -> list[GameLogEntry]:
        """The player's game log. ``player_id`` is the id of a player the provider
        returned, never a raw request value."""
        return cached(
            self.cache,
            cache_key("gamelog", player_id),
            _GAME_LOG_TTL_SECONDS,
            lambda: self.provider.get_player_game_log(player_id),
        )

    def _offer_clock(self, event: Event | None) -> dict[str, Any]:
        """The clock of a player's offers: the next event's, or an upcoming one without it."""
        if event is not None:
            return self.clock(event)
        return {
            "now": codecs.iso(self.now),
            "threshold_status": "upcoming",
            "stale_after_seconds": self.stale_after_seconds("upcoming"),
            "score_updated_at": None,
        }

    def player_props(
        self,
        player: Player,
        market: str,
        window: str = "10",
        split: str = "all",
        *,
        trend_stress: bool = False,
    ) -> PlayerPropsOut:
        event, opponent = self._next_event(player)
        found = self.provider.get_prop_offers(player.id, market) if event else []
        offers = codecs.offers(found)
        clock = self._offer_clock(event)
        entries = self._game_log(player.id)
        log = codecs.game_log(entries, market)
        selection: dict[str, Any] = {
            "window": window,
            "split": split,
            "opponent": opponent.id if opponent else None,
        }
        c = self.prov.carrier()
        rows = c.calc(
            "prop.offer_rows",
            offers=offers,
            clock=clock,
            bind={
                "offers[*].sportsbook.key": "book_keys",
                "offers[*].is_stale": "stale",
                "offers[*].is_best_over": "best_over_marks",
                "offers[*].is_best_under": "best_under_marks",
                "offers[*].line": "lines",
                "offers[*].over": "over",
                "offers[*].under": "under",
            },
        )
        line = c.calc(
            "prop.consensus_line", offers=offers, clock=clock, bind={"consensus_line": "line"}
        )
        restated = (
            c.calc(
                "dollars.prop_offers",
                offers=offers,
                clock=clock,
                bind={"offers[*].over_dollars": "over", "offers[*].under_dollars": "under"},
            )
            if self.dollars.on
            else None
        )
        games = c.calc(
            "prop.game_log",
            log=log,
            **selection,
            bind={"game_log[*].event_id": "event_ids", "game_log[*].value": "values"},
        )
        grading = c.calc(
            "prop.grading_line", offers=offers, clock=clock, log=log, bind={"hit_rate.line": "line"}
        )
        rate = c.calc(
            "prop.hit_rate",
            offers=offers,
            clock=clock,
            log=log,
            **selection,
            bind={f"hit_rate.{name}": name for name in _HIT_RATE_OUTPUTS},
        )
        means = c.calc(
            "prop.averages",
            log=log,
            **selection,
            bind={f"averages.{name}": name for name in _AVERAGE_OUTPUTS},
        )
        # The provider entry of each selected game, by position: the same selection run on
        # the log with each row's index, so two entries of one event never swap labels.
        with_market = [entry for entry in entries if market in entry.stats]
        picked = select_games(
            [[*row, index] for index, row in enumerate(log)], window, split, selection["opponent"]
        )
        chosen = [with_market[row[4]] for row in picked]
        if [entry.event_id for entry in chosen] != games["event_ids"]:
            raise ProvenanceIncomplete("game_log", "the selected games differ")
        graded_line = grading["line"]
        offer_rows = [
            PropOfferOut(
                sportsbook=self.book_ref(offer.sportsbook_id),
                status=self._api_status(offer.status),  # type: ignore[arg-type]
                line=rows["lines"][i],
                over=PriceOut(**rows["over"][i]) if rows["over"][i] is not None else None,
                under=PriceOut(**rows["under"][i]) if rows["under"][i] is not None else None,
                last_updated=offer.last_updated
                if self._api_status(offer.status) != "unavailable"
                else None,
                is_stale=rows["stale"][i],
                is_best_over=rows["best_over_marks"][i],
                is_best_under=rows["best_under_marks"][i],
                over_dollars=_dollars(restated, "over", i),
                under_dollars=_dollars(restated, "under", i),
            )
            for i, offer in enumerate(found)
        ]
        game_log = [
            GameLogEntryOut(
                event_id=event_id,
                date=entry.game_time,
                opponent=self.team_ref(entry.opponent_team_id),
                is_home=entry.is_home,
                value=value,
                result="push"
                if value == graded_line
                else "over"
                if value > graded_line
                else "under",
            )
            for entry, event_id, value in zip(
                chosen, games["event_ids"], games["values"], strict=True
            )
        ]
        stress = (
            self._trend_stress(
                offers, clock, entries, market, selection, (graded_line, rate), player.id
            )
            if trend_stress
            else None
        )
        return c.seal(
            PlayerPropsOut(
                player=self.player_out(player),
                market=market,
                available_markets=player.prop_markets,
                window=window,  # type: ignore[arg-type]
                split=split,  # type: ignore[arg-type]
                next_event=self.event_summary(event) if event else None,
                opponent=opponent,
                offers=offer_rows,
                consensus_line=line["line"],
                game_log=game_log,
                hit_rate=HitRateOut(
                    line=graded_line,
                    line_source="consensus" if line["line"] is not None else "season_median",
                    **{name: rate[name] for name in _HIT_RATE_OUTPUTS},
                ),
                averages=AveragesOut(**{name: means[name] for name in _AVERAGE_OUTPUTS}),
                caveat=HIT_RATE_CAVEAT,
                as_of=self.now,
                data_mode=self.provider.data_mode,  # type: ignore[arg-type]
                trend_stress=stress,
            )
        )

    def _trend_stress(
        self,
        offers: list[list[Any]],
        clock: dict[str, Any],
        entries: list[GameLogEntry],
        market: str,
        selection: dict[str, Any],
        analyzer: tuple[float, Out],
        player_id: str,
    ) -> TrendStressOut:
        """The trend stress test of a player props answer (F10): built only here, from the
        same offers, clock and game log entries as the hit rate beside it, in its own
        carrier. Refused (500 ``trend_stress_incomplete``) when its line or recent counts
        differ from that hit rate's: nothing is guessed."""
        graded_line, rate = analyzer
        t = self.prov.carrier()
        out = t.calc(
            "prop.trend_stress",
            offers=offers,
            clock=clock,
            trend_log=codecs.trend_log(entries, market),
            **selection,
            bind={path: output for output, path in _TREND_PATHS.items()},
        )
        if (out["line"], out["recent_over_count"], out["recent_sample_size"]) != (
            graded_line,
            rate["over_count"],
            rate["sample_size"],
        ):
            logger.error(
                "trend_stress_incomplete",
                extra={
                    "player": player_id,
                    "market": market,
                    "window": selection["window"],
                    "split": selection["split"],
                },
            )
            raise ApiError(
                500,
                "trend_stress_incomplete",
                "The trend stress test of this answer could not be verified, so none is given.",
            )
        overtime = out["ot_reported"]
        return t.seal(
            TrendStressOut(
                as_of=out["as_of"],
                verdict=out["verdict"],
                recent=TrendSampleOut(
                    over_count=out["recent_over_count"],
                    sample_size=out["recent_sample_size"],
                    rate=out["recent_rate"],
                ),
                baseline=TrendBaselineOut(
                    over_count=out["baseline_over_count"],
                    sample_size=out["baseline_sample_size"],
                    rate=out["baseline_rate"],
                    ci_low=out["baseline_ci_low"],
                    ci_high=out["baseline_ci_high"],
                ),
                shared_games=out["shared_games"],
                same_games=out["same_games"],
                material_change=out["material_change"],
                leave_one_out=TrendLeaveOneOutOut(
                    flag=out["loo_flag"],
                    rate_low=out["loo_rate_low"],
                    rate_high=out["loo_rate_high"],
                    baseline_rate_low=out["loo_baseline_rate_low"],
                    baseline_rate_high=out["loo_baseline_rate_high"],
                ),
                overtime=TrendOvertimeOut(
                    reported=overtime,
                    unknown_games=out["ot_unknown_games"],
                    recent_games=out["ot_recent_games"],
                    baseline_games=out["ot_baseline_games"],
                    recent=TrendSampleOut(
                        over_count=out["ot_recent_over_count"],
                        sample_size=out["ot_recent_sample_size"],
                        rate=out["ot_recent_rate"],
                    )
                    if overtime
                    else None,
                    baseline=TrendSampleOut(
                        over_count=out["ot_baseline_over_count"],
                        sample_size=out["ot_baseline_sample_size"],
                        rate=out["ot_baseline_rate"],
                    )
                    if overtime
                    else None,
                    flag=out["ot_flag"],
                ),
            )
        )

    def props_board(self, league: str | None, market: str | None) -> list[PropBoardRowOut]:
        """The prop board, optionally for one league and one prop market.

        ``None`` means no filter. A league the provider does not have, or a market that is
        not a prop market of the chosen league (of any league without a league filter),
        matches no row: the answer is an empty list and nothing is computed or cached for
        it. The cache therefore only ever holds entries for filter values that exist, each
        under its own key. With provenance the rows are built in the request: no cache is
        read or written.
        """
        prop_markets = {lg.key: set(lg.prop_markets) for lg in self.provider.list_leagues()}
        if league is not None and league not in prop_markets:
            return []
        if market is not None:
            offered = (
                prop_markets[league] if league is not None else set().union(*prop_markets.values())
            )
            if market not in offered:
                return []
        if self.prov.enabled:
            return self._props_board(league, market)
        return cached(
            self.cache,
            cache_key("propsboard", league, market, *self._dollar_key()),
            _BOARD_TTL_SECONDS,
            lambda: self._props_board(league, market),
        )

    def _props_board(self, league: str | None, market: str | None) -> list[PropBoardRowOut]:
        rows: list[PropBoardRowOut] = []
        for player in self.provider.list_players(league=league):
            markets = [m for m in player.prop_markets if market is None or m == market]
            if not markets:
                continue
            event, _ = self._next_event(player)
            if event is None:
                continue
            offers = self.provider.get_prop_offers(player.id)
            entries = self._game_log(player.id)
            clock = self.clock(event)
            for prop_market in markets:
                market_offers = codecs.offers(o for o in offers if o.market == prop_market)
                if not market_offers:
                    # No sportsbook lists this player for this game (replay: did not play).
                    continue
                recent = [entry[3] for entry in codecs.game_log(entries, prop_market)][
                    :_BOARD_WINDOW
                ]
                c = self.prov.carrier()
                line = c.calc(
                    "prop.consensus_line",
                    offers=market_offers,
                    clock=clock,
                    bind={"consensus_line": "line"},
                )
                best = c.calc(
                    "prop.best_prices",
                    offers=market_offers,
                    clock=clock,
                    bind={
                        "best_over.price": "over",
                        "best_over.sportsbook.key": "over_book",
                        "best_under.price": "under",
                        "best_under.sportsbook.key": "under_book",
                    },
                )
                restated = (
                    c.calc(
                        "dollars.prop_offers",
                        offers=market_offers,
                        clock=clock,
                        bind={"best_over.dollars": "best_over", "best_under.dollars": "best_under"},
                    )
                    if self.dollars.on
                    else None
                )
                rate = c.calc(
                    "prop.board_hit_rate",
                    offers=market_offers,
                    clock=clock,
                    recent_values=recent,
                    bind={
                        "l10_hit_rate": "rate",
                        "l10_over_count": "over_count",
                        "l10_sample": "sample_size",
                    },
                )
                rows.append(
                    c.seal(
                        PropBoardRowOut(
                            player=self.player_out(player),
                            event=self.event_summary(event),
                            market=prop_market,
                            consensus_line=line["line"],
                            best_over=self._side(
                                {"over": best["over"], "over_book": best["over_book"]},
                                "over",
                                _dollars(restated, "best_over"),
                            ),
                            best_under=self._side(
                                {"under": best["under"], "under_book": best["under_book"]},
                                "under",
                                _dollars(restated, "best_under"),
                            ),
                            l10_hit_rate=rate["rate"],
                            l10_over_count=rate["over_count"],
                            l10_sample=rate["sample_size"],
                        )
                    )
                )
        rows.sort(key=lambda r: (r.event.start_time, r.event.id, r.player.name, r.market))
        return rows


__all__ = [
    "HIT_RATE_CAVEAT",
    "SYNTHETIC_NOTICE",
    "VALUE_CAVEAT",
    "VALUE_METHOD",
    "BestQuote",
    "Board",
    "PriceOut",
    "QuoteRow",
    "consensus_line",
]
