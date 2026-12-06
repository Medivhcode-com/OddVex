"""The synthetic fixture provider of each of the seven feeds. Private to the package.

Everything here is invented: the regulators, the exchange venues, the house rules, the
statuses and the reports. The sportsbooks, teams, players and events are those of the
synthetic sports provider, whose names are fictional too. The state codes are real; every
status attached to them is invented (OQ-41). Every source string says "synthetic" or
"fixture".

Each answer is a pure function of the sports provider's seed and clock: nothing is stored
or cached, and the same seed and clock give the same answer. Reference rows (house rules,
catalogs, licences, venue statuses, fees) are dated relative to the provider's date, so
there is always a row checked 3 days ago, one 45 days ago and one 120 days ago (older than
90 days), whatever the date.
"""

from __future__ import annotations

import hashlib
import math
import struct
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from ...quant import american_to_decimal, no_vig
from ..base import Event, ProviderHealth
from ..synthetic import WINDOW_DAYS_AHEAD, WINDOW_DAYS_BACK, SyntheticProvider
from .box_scores import BoxScore, PlayerStatLine
from .common import US_STATE_CODES, normalize_state
from .exchange import (
    ContractQuote,
    ContractStatus,
    ExchangeContract,
    ExchangeVenue,
    FeeFormula,
    FeeRounding,
    FeeSchedule,
)
from .house_rules import HouseRule, RuleTopic, RuleTreatment, RuleVerification
from .lineups import LineupKind, LineupStatus, LineupValue
from .slip_reader import SlipReading
from .state_catalog import BookLicence, MarketApproval, StateBookEntry, StateMarketEntry
from .venue_status import VenueStateStatus, VenueStatus

PROVIDER_NAME = "fixture"

#: Players of each side that the lineup and box-score fixtures report: the first four of
#: the synthetic roster (every synthetic roster has four).
PLAYERS_PER_SIDE = 4


class _Fixture:
    name = PROVIDER_NAME
    data_mode = "synthetic"

    def __init__(self, sports: SyntheticProvider) -> None:
        self._sports = sports

    def now(self) -> datetime:
        return self._sports.now()

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.name,
            data_mode=self.data_mode,
            status="ok",
            checked_at=self.now(),
            detail="Synthetic fixture: fictional data computed from the synthetic schedule; "
            "no external source.",
        )

    # ---------------------------------------------------------------- helpers
    def _u(self, *keys: object) -> float:
        """A number in [0, 1) that depends only on the seed and ``keys``."""
        text = "|".join(str(key) for key in ("p05", self._sports.seed, *keys))
        digest = hashlib.blake2b(text.encode(), digest_size=8).digest()
        return int.from_bytes(digest, "big") / 2**64

    def _today(self) -> date:
        return self.now().astimezone(UTC).date()

    def _days_ago(self, days: int) -> date:
        return self._today() - timedelta(days=days)

    def _midnight(self, days_ago: int) -> datetime:
        """00:00 UTC ``days_ago`` days before the provider's date."""
        return datetime.combine(self._days_ago(days_ago), time(0), tzinfo=UTC)

    def _prov(self, provider_id: str, fetched_at: datetime) -> dict[str, Any]:
        return {"provider": self.name, "provider_id": provider_id, "fetched_at": fetched_at}

    def _roster(self, team_id: str) -> list[str]:
        return [p.id for p in self._sports.list_players(team_id=team_id)][:PLAYERS_PER_SIDE]


# ------------------------------------------------------------------ lineups
SOURCE_TEAM_REPORT = "Synthetic team report (fixture)"
SOURCE_INJURY_REPORT = "Synthetic injury report (fixture)"
SOURCE_NEWS = "Synthetic news desk (fixture)"
SOURCE_WEATHER = "Synthetic weather service (fixture)"
#: Leagues whose games get a weather report.
WEATHER_LEAGUES = frozenset({"nfl", "mlb", "soccer"})
#: About one player in twelve is on the injury report; about one team in five has news.
INJURY_SHARE = 1 / 12
NEWS_SHARE = 1 / 5


class FixtureLineups(_Fixture):
    """For an event that starts at S:

    - nothing before S - 24 h;
    - each of the first four players of each side: ``lineup`` ``expected`` (as of
      S - 24 h); from S - c, where c is 30 to 60 minutes by hash, ``confirmed`` (as of
      S - c);
    - about one player in twelve (by hash): ``injury`` ``questionable`` from S - 20 h,
      then ``injury`` ``out`` and ``lineup`` ``out`` from S - c;
    - about one team in five: a team-level ``news`` ``reported`` from S - 12 h;
    - NFL, MLB and soccer: an event-level ``weather`` ``reported`` from S - 6 h.

    At most 2 + 8 + 8 + 1 = 19 records. ``as_of`` is when the current status was
    reported, and neither it nor ``provider_id`` changes until the status does.
    """

    def confirmation_time(self, event: Event) -> datetime:
        minutes = 30 + int(self._u("confirm", event.id) * 31)
        return event.start_time - timedelta(minutes=minutes)

    def is_injured(self, event_id: str, player_id: str) -> bool:
        return self._u("injury", event_id, player_id) < INJURY_SHARE

    def has_news(self, event_id: str, team_id: str) -> bool:
        return self._u("news", event_id, team_id) < NEWS_SHARE

    def list_status(self, event_id: str) -> list[LineupStatus]:
        event = self._sports.get_event(event_id)
        if event is None:
            return []
        now = self.now()
        start = event.start_time
        if now < start - timedelta(hours=24):
            return []
        confirmed_at = self.confirmation_time(event)
        confirmed = now >= confirmed_at
        records: list[LineupStatus] = []

        def add(
            team_id: str | None,
            player_id: str | None,
            kind: LineupKind,
            status: LineupValue,
            source: str,
            as_of: datetime,
        ) -> None:
            subject = f"{team_id or '-'}:{player_id or '-'}"
            records.append(
                LineupStatus(
                    **self._prov(f"fix:status:{event.id}:{subject}:{kind}", now),
                    event_id=event.id,
                    team_id=team_id,
                    player_id=player_id,
                    kind=kind,
                    status=status,
                    source=source,
                    as_of=as_of,
                )
            )

        for team_id in (event.home_team_id, event.away_team_id):
            if self.has_news(event.id, team_id) and now >= start - timedelta(hours=12):
                add(team_id, None, "news", "reported", SOURCE_NEWS, start - timedelta(hours=12))
            for player_id in self._roster(team_id):
                injured = self.is_injured(event.id, player_id)
                if injured and now >= start - timedelta(hours=20):
                    if confirmed:
                        add(team_id, player_id, "injury", "out", SOURCE_INJURY_REPORT, confirmed_at)
                    else:
                        add(
                            team_id,
                            player_id,
                            "injury",
                            "questionable",
                            SOURCE_INJURY_REPORT,
                            start - timedelta(hours=20),
                        )
                if confirmed:
                    status: LineupValue = "out" if injured else "confirmed"
                    add(team_id, player_id, "lineup", status, SOURCE_TEAM_REPORT, confirmed_at)
                else:
                    add(
                        team_id,
                        player_id,
                        "lineup",
                        "expected",
                        SOURCE_TEAM_REPORT,
                        start - timedelta(hours=24),
                    )
        if event.league in WEATHER_LEAGUES and now >= start - timedelta(hours=6):
            add(None, None, "weather", "reported", SOURCE_WEATHER, start - timedelta(hours=6))
        return records


# --------------------------------------------------------------- box scores
SOURCE_STATS = "Synthetic stats desk (fixture)"
#: Steps of each player's progress curve per stat.
SHARE_STEPS = 24
#: The stat of each league that adds up to a team's score. NHL ``points`` (goals and
#: assists) does not, and the other synthetic stats are not scoring.
SCORE_STATS: dict[str, str] = {"nba": "points"}


class FixtureBoxScores(_Fixture):
    """Status, score and clock come from the sports provider's event, read once; the
    played fraction is taken at that event's ``fetched_at``.

    - Final: each player's line is ``final_stat_line``, the line the game log shows. It
      is not reconciled with the score (the synthetic game log is not either).
    - Live: each stat is ``floor(final x share(f))``, where ``f`` is the played fraction
      and ``share`` is a step curve of 24 hashed steps per player, event and stat,
      non-decreasing with ``share(1) = 1``. A stat that adds up to the team's score
      (``SCORE_STATS``: NBA points) is also held to the team's live score: its share is at
      most ``live score / sum of the reported players' final values``, so the reported
      players never have more points between them than their team. Both bounds only grow
      during a game, so a live figure never falls (the synthetic stats are never
      negative) and ends at the final line.
    - ``None`` before the start and for an unknown event.
    """

    def share(self, player_id: str, event_id: str, stat: str, fraction: float) -> int:
        """Steps passed by ``fraction`` (0 to 24)."""
        return sum(
            1
            for step in range(SHARE_STEPS)
            if self._u("share", player_id, event_id, stat, step) <= fraction
        )

    def get_box_score(self, event_id: str) -> BoxScore | None:
        event = self._sports.get_event(event_id)
        if event is None or event.status == "upcoming" or event.score is None:
            return None
        at = event.fetched_at
        final = event.status == "final"
        fraction = 1.0 if final else (self._sports.played_fraction(event.id, at) or 0.0)
        clock = None if final else self._sports.game_clock(event.id, at)
        score_stat = SCORE_STATS.get(event.league)
        lines: list[PlayerStatLine] = []
        for team_id, team_score in (
            (event.home_team_id, event.score.home),
            (event.away_team_id, event.score.away),
        ):
            finals = [
                (player_id, stats)
                for player_id in self._roster(team_id)
                if (stats := self._sports.final_stat_line(player_id, event.id)) is not None
            ]
            scored = sum(stats.get(score_stat, 0.0) for _, stats in finals) if score_stat else 0
            for player_id, stats in finals:
                if not final:
                    live: dict[str, float] = {}
                    for key, value in stats.items():
                        # Exact fractions: the floor is of the true value, never of a
                        # float rounded up to the next whole number.
                        share = Fraction(
                            self.share(player_id, event.id, key, fraction), SHARE_STEPS
                        )
                        if key == score_stat and scored > 0:
                            share = min(share, Fraction(team_score) / Fraction(scored))
                        live[key] = float(math.floor(Fraction(value) * share))
                    stats = live
                lines.append(PlayerStatLine(player_id=player_id, team_id=team_id, stats=stats))
        return BoxScore(
            **self._prov(f"fix:box:{event.id}", at),
            event_id=event.id,
            league=event.league,
            status="final" if final else "live",
            score=event.score,
            period_text=event.period_text,
            period=clock[0] if clock else None,
            period_seconds_left=clock[1] if clock else None,
            players=lines,
            source=SOURCE_STATS,
            as_of=at,
        )


# -------------------------------------------------------------- house rules
@dataclass(frozen=True)
class _Rule:
    book: str
    league: str
    market: str
    topic: RuleTopic
    treatment: RuleTreatment
    verification: RuleVerification
    checked_days_ago: int
    state: str | None = None
    from_days_ago: int = 200
    to_days_ago: int | None = None
    version: int = 1


#: Who publishes each book's rules, and the citation prefix.
RULE_SOURCES = {
    "northline": ("Northline house rules (synthetic)", "SYN-NL-RULES"),
    "cardinal": ("Cardinal Sports house rules (synthetic)", "SYN-CS-RULES"),
}
#: The section of the rules each topic is cited from.
RULE_SECTIONS: dict[str, str] = {
    "player_did_not_play": "4.1",
    "player_left_early": "4.2",
    "overtime": "4.3",
    "regulation_time": "5.1",
}
#: A short paraphrase for each (topic, treatment); never a book's wording.
RULE_DETAILS: dict[tuple[str, str], str] = {
    ("player_did_not_play", "void"): (
        "The bet is void and the stake returned if the player does not take part."
    ),
    ("player_left_early", "action"): (
        "The bet stands once the player has taken part, even if the player leaves early."
    ),
    ("player_left_early", "void"): "The bet is void if the player leaves before the end.",
    ("overtime", "included"): "Overtime counts towards the result.",
    ("regulation_time", "excluded"): (
        "Settled on regulation time only; extra time and penalties do not count."
    ),
}
RULE_TOPIC_ORDER: tuple[RuleTopic, ...] = (
    "player_did_not_play",
    "player_left_early",
    "overtime",
    "postponement",
    "stat_correction",
    "regulation_time",
)
NBA_RULE_MARKETS = ("points", "rebounds", "assists", "threes")


def _rule_table() -> tuple[_Rule, ...]:
    rows: list[_Rule] = []
    for market in NBA_RULE_MARKETS:
        for book, checked in (("northline", 3), ("cardinal", 45)):
            verification: RuleVerification = (
                "unverified" if (book, market) == ("cardinal", "threes") else "verified"
            )
            left_early: RuleTreatment = "action" if book == "northline" else "void"
            # Northline's points rule for a player who leaves early was changed 200 days
            # ago: version 1 is kept as history.
            version = 2 if (book, market) == ("northline", "points") else 1
            rows.append(
                _Rule(book, "nba", market, "player_did_not_play", "void", verification, checked)
            )
            rows.append(
                _Rule(
                    book,
                    "nba",
                    market,
                    "player_left_early",
                    left_early,
                    verification,
                    checked,
                    version=version,
                )
            )
            rows.append(_Rule(book, "nba", market, "overtime", "included", verification, checked))
    rows.append(
        _Rule(
            "northline",
            "nba",
            "points",
            "player_left_early",
            "void",
            "verified",
            201,
            from_days_ago=500,
            to_days_ago=200,
        )
    )
    rows.append(
        _Rule(
            "northline", "nba", "points", "player_left_early", "void", "verified", 120, state="NJ"
        )
    )
    for book in ("northline", "cardinal"):
        rows.append(
            _Rule(book, "soccer", "moneyline", "regulation_time", "excluded", "verified", 120)
        )
    return tuple(rows)


RULES = _rule_table()


class FixtureHouseRules(_Fixture):
    """Northline and Cardinal Sports, NBA points, rebounds, assists and threes, three
    topics each (24 rows; Cardinal's threes rows are unverified); a superseded version of
    Northline's points rule for a player who leaves early; an NJ row that replaces it in
    NJ; and both books' soccer moneyline rule on regulation time: 28 rows. The other four
    synthetic books have no rules."""

    def list_rules(
        self,
        sportsbook_key: str,
        league: str,
        market: str,
        state: str | None = None,
        on_date: date | None = None,
    ) -> list[HouseRule]:
        code = normalize_state(state) if state is not None else None
        if state is not None and code is None:
            return []
        day = on_date or self._today()
        now = self.now()
        chosen: dict[str, HouseRule] = {}
        for spec in RULES:
            if (spec.book, spec.league, spec.market) != (sportsbook_key, league, market):
                continue
            if spec.state not in (None, code):
                continue
            row = self._record(spec, now)
            if not row.in_force_on(day):
                continue
            # A row for the state replaces the general row of the same topic.
            if spec.state is None and row.topic in chosen:
                continue
            chosen[row.topic] = row
        return [chosen[topic] for topic in RULE_TOPIC_ORDER if topic in chosen]

    def _record(self, spec: _Rule, now: datetime) -> HouseRule:
        source, reference = RULE_SOURCES[spec.book]
        rule_id = (
            f"fix:rule:{spec.book}:{spec.league}:{spec.market}:{spec.topic}:"
            f"{spec.state or 'all'}:v{spec.version}"
        )
        return HouseRule(
            **self._prov(rule_id, now),
            rule_id=rule_id,
            sportsbook_key=spec.book,
            league=spec.league,
            market=spec.market,
            topic=spec.topic,
            treatment=spec.treatment,
            detail=RULE_DETAILS[(spec.topic, spec.treatment)],
            state=spec.state,
            effective_from=self._days_ago(spec.from_days_ago),
            effective_to=None if spec.to_days_ago is None else self._days_ago(spec.to_days_ago),
            verification=spec.verification,
            source=source,
            source_ref=f"{reference} section {RULE_SECTIONS[spec.topic]}",
            as_of=self._midnight(spec.checked_days_ago),
        )


# ------------------------------------------------------------ state catalog
@dataclass(frozen=True)
class _Regulator:
    name: str
    code: str
    checked_days_ago: int


#: The three states the fixture holds a catalog for. Fictional regulators.
REGULATORS: dict[str, _Regulator] = {
    "NJ": _Regulator("Synthetic Gaming Board A (fixture)", "SYN-NJ", 3),
    "CO": _Regulator("Synthetic Gaming Board B (fixture)", "SYN-CO", 45),
    "NY": _Regulator("Synthetic Gaming Board C (fixture)", "SYN-NY", 120),
}
#: Days since every catalog status took effect.
CATALOG_IN_FORCE_DAYS = 200
BOOK_LICENCES: dict[str, dict[str, BookLicence]] = {
    "NJ": {
        "northline": "licensed",
        "cardinal": "licensed",
        "summit": "licensed",
        "kestrel": "not_licensed",
    },
    "CO": {"northline": "licensed", "kestrel": "licensed", "cardinal": "not_licensed"},
    "NY": {"northline": "licensed", "summit": "licensed"},
}


def _catalog_status(state: str, league: str, market: str, is_prop: bool) -> MarketApproval | None:
    """The invented status of one market in one state; ``None`` when it is not listed."""
    if state == "NJ":
        return "not_approved" if (league, market) == ("soccer", "shots") else "approved"
    if state == "CO":
        return "not_approved" if (league, market) == ("nba", "threes") else "approved"
    if state == "NY":
        if league == "mlb":
            return None
        return "not_approved" if league == "nfl" and is_prop else "approved"
    return None


class FixtureStateCatalog(_Fixture):
    """NJ lists every (league, market) pair of the synthetic leagues, soccer shots not
    approved; CO lists every pair, NBA threes not approved; NY lists every pair but MLB's,
    the three NFL props not approved. Sportsbooks: NJ northline, cardinal and summit
    licensed and kestrel not; CO northline and kestrel licensed and cardinal not; NY
    northline and summit licensed. Every other state, market and book is unknown."""

    def list_states(self) -> list[str]:
        return list(REGULATORS)

    def list_markets(self, state: str | None) -> list[StateMarketEntry]:
        code = normalize_state(state)
        regulator = REGULATORS.get(code or "")
        if code is None or regulator is None:
            return []
        now = self.now()
        rows: list[StateMarketEntry] = []
        for league in self._sports.list_leagues():
            pairs = [(m, False) for m in league.markets] + [(m, True) for m in league.prop_markets]
            for market, is_prop in pairs:
                status = _catalog_status(code, league.key, market, is_prop)
                if status is None:
                    continue
                rows.append(
                    StateMarketEntry(
                        **self._prov(f"fix:market:{code}:{league.key}:{market}", now),
                        state=code,
                        league=league.key,
                        market=market,
                        status=status,
                        regulator=regulator.name,
                        effective_from=self._days_ago(CATALOG_IN_FORCE_DAYS),
                        source=regulator.name,
                        source_ref=f"{regulator.code}-CATALOG item {len(rows) + 1}",
                        as_of=self._midnight(regulator.checked_days_ago),
                    )
                )
        return rows

    def get_market_status(self, state: str | None, league: str, market: str) -> StateMarketEntry:
        code = normalize_state(state)
        for row in self.list_markets(code):
            if (row.league, row.market) == (league, market):
                return row
        return StateMarketEntry.unknown(
            self.name, self.now(), state=code, league=league, market=market
        )

    def get_book_status(self, state: str | None, sportsbook_key: str) -> StateBookEntry:
        code = normalize_state(state)
        regulator = REGULATORS.get(code or "")
        status = BOOK_LICENCES.get(code or "", {}).get(sportsbook_key)
        now = self.now()
        if code is None or regulator is None or status is None:
            return StateBookEntry.unknown(self.name, now, state=code, sportsbook_key=sportsbook_key)
        return StateBookEntry(
            **self._prov(f"fix:book:{code}:{sportsbook_key}", now),
            state=code,
            sportsbook_key=sportsbook_key,
            status=status,
            regulator=regulator.name,
            source=regulator.name,
            source_ref=f"{regulator.code}-LICENCES",
            as_of=self._midnight(regulator.checked_days_ago),
        )


# ----------------------------------------------------------------- exchange
#: The two fictional exchange venues, shared with the venue-status fixture.
VENUES: dict[str, str] = {"quillmark": "Quillmark Exchange", "fernhollow": "Fernhollow Markets"}
#: Leagues the fixture lists contracts for.
CONTRACT_LEAGUES = frozenset({"nba", "nhl"})
CONTRACT_MARKET = "moneyline"
CONTRACT_OUTCOME = "home"
_CONTRACT_STATUS: dict[str, ContractStatus] = {
    "upcoming": "open",
    "live": "halted",
    "final": "settled",
}
#: Days since each venue's fee schedule took effect.
FEE_IN_FORCE_DAYS = 200


@dataclass(frozen=True)
class _Fee:
    formula: FeeFormula
    rate: Decimal | None
    rounding: FeeRounding
    reference: str


FEES: dict[str, _Fee] = {
    "quillmark": _Fee(
        "rate_of_price_times_complement", Decimal("0.07"), "up_to_cent_per_order", "SYN-QM-FEES v3"
    ),
    "fernhollow": _Fee("rate_of_profit", Decimal("0.10"), "none", "SYN-FH-FEES v1"),
}
_ONE_CENT = Decimal("0.01")


def _venue_source(venue_key: str) -> str:
    return f"{VENUES[venue_key]} (synthetic)"


class FixtureExchange(_Fixture):
    """One "home side wins" contract per venue for each NBA and NHL event of the sports
    provider's window (3 days back to 4 days ahead): ``open`` before the start, ``halted``
    while live, ``settled`` once final. Fernhollow's NHL contracts settle on regulation
    time, so they are ``uncertain`` matches of the moneyline market (which counts
    overtime); the others are ``exact``.

    An open contract's quote comes from the first open, priced book in the sports
    provider's moneyline odds, de-vigged with ``quant.no_vig``: the mid is the no-vig home
    probability in whole cents (rounded half up), bid one cent below, ask one cent above,
    each kept within 1 to 99 cents; the last trade is the mid. No open book, no quote.

    Fees: Quillmark ``rate_of_price_times_complement`` 0.07, the order's fee rounded up to
    the cent; Fernhollow ``rate_of_profit`` 0.10, not rounded.
    """

    def list_venues(self) -> list[ExchangeVenue]:
        now = self.now()
        return [
            ExchangeVenue(
                **self._prov(f"fix:venue:{key}", now),
                key=key,
                name=name,
                source=_venue_source(key),
                as_of=self._midnight(3),
            )
            for key, name in VENUES.items()
        ]

    def _listed_event(self, event_id: str) -> Event | None:
        event = self._sports.get_event(event_id)
        if event is None or event.league not in CONTRACT_LEAGUES:
            return None
        day = event.start_time.astimezone(UTC).date()
        today = self._today()
        if (
            not today - timedelta(days=WINDOW_DAYS_BACK)
            <= day
            <= today + timedelta(days=WINDOW_DAYS_AHEAD)
        ):
            return None
        return event

    def _contract(self, venue_key: str, event: Event) -> ExchangeContract:
        home = self._sports.get_team(event.home_team_id)
        regulation_only = venue_key == "fernhollow" and event.league == "nhl"
        contract_id = f"fix:{venue_key}:{event.id}:{CONTRACT_MARKET}:{CONTRACT_OUTCOME}"
        return ExchangeContract(
            **self._prov(contract_id, event.fetched_at),
            contract_id=contract_id,
            venue_key=venue_key,
            title=f"{home.name if home else 'Home side'} win on {event.start_time:%Y-%m-%d}",
            status=_CONTRACT_STATUS[event.status],
            event_id=event.id,
            market=CONTRACT_MARKET,
            outcome_key=CONTRACT_OUTCOME,
            match="uncertain" if regulation_only else "exact",
            closes_at=event.start_time,
            resolution_source="Synthetic league result (fixture)",
            resolution_note=(
                "Settled on regulation time only; overtime and shootouts do not count."
                if regulation_only
                else "Overtime counts."
            ),
            source=_venue_source(venue_key),
            as_of=event.fetched_at,
        )

    def list_contracts(self, event_id: str, venue_key: str | None = None) -> list[ExchangeContract]:
        event = self._listed_event(event_id)
        if event is None:
            return []
        return [
            self._contract(key, event) for key in VENUES if venue_key is None or key == venue_key
        ]

    def get_contract(self, contract_id: str) -> ExchangeContract | None:
        parts = contract_id.split(":")
        if (
            len(parts) != 5
            or parts[0] != "fix"
            or parts[1] not in VENUES
            or parts[3:] != [CONTRACT_MARKET, CONTRACT_OUTCOME]
        ):
            return None
        event = self._listed_event(parts[2])
        return None if event is None else self._contract(parts[1], event)

    def get_quote(self, contract_id: str) -> ContractQuote | None:
        contract = self.get_contract(contract_id)
        if contract is None or contract.status != "open" or contract.event_id is None:
            return None
        for snapshot in self._sports.get_odds(contract.event_id, CONTRACT_MARKET):
            if snapshot.status != "open" or not snapshot.outcomes:
                continue
            keys = [outcome.key for outcome in snapshot.outcomes]
            if CONTRACT_OUTCOME not in keys:
                continue
            fair = no_vig(
                [american_to_decimal(outcome.price_american) for outcome in snapshot.outcomes]
            ).fair_probabilities[keys.index(CONTRACT_OUTCOME)]
            mid = int((Decimal(str(fair)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            mid = min(max(mid, 1), 99)
            return ContractQuote(
                **self._prov(f"fix:quote:{contract.contract_id}", self.now()),
                contract_id=contract.contract_id,
                venue_key=contract.venue_key,
                yes_bid=max(mid - 1, 1) * _ONE_CENT,
                yes_ask=min(mid + 1, 99) * _ONE_CENT,
                last_trade=mid * _ONE_CENT,
                source=_venue_source(contract.venue_key),
                as_of=snapshot.last_updated or self.now(),
            )
        return None

    def get_fee_schedule(self, contract_id: str, on_date: date | None = None) -> FeeSchedule | None:
        contract = self.get_contract(contract_id)
        if contract is None:
            return None
        effective_from = self._days_ago(FEE_IN_FORCE_DAYS)
        if (on_date or self._today()) < effective_from:
            return None
        fee = FEES[contract.venue_key]
        return FeeSchedule(
            **self._prov(f"fix:fees:{contract.venue_key}", self.now()),
            venue_key=contract.venue_key,
            formula=fee.formula,
            rate=fee.rate,
            rounding=fee.rounding,
            effective_from=effective_from,
            source=f"{VENUES[contract.venue_key]} fee schedule (synthetic)",
            source_ref=fee.reference,
            as_of=self._midnight(3),
        )


# ------------------------------------------------------------- venue status
@dataclass(frozen=True)
class _VenueEntry:
    status: VenueStatus
    reference: str


VENUE_STATUSES: dict[tuple[str, str], _VenueEntry] = {
    ("quillmark", "NJ"): _VenueEntry("available", "SYN-NJ-VENUES 3"),
    ("quillmark", "CO"): _VenueEntry("restricted", "SYN-CO-VENUES 2"),
    ("quillmark", "NY"): _VenueEntry("under_order", "SYN-NY-ORDER 7"),
    ("fernhollow", "NJ"): _VenueEntry("available", "SYN-NJ-VENUES 4"),
    ("fernhollow", "CO"): _VenueEntry("available", "SYN-CO-VENUES 5"),
}


class FixtureVenueStatus(_Fixture):
    """Quillmark: NJ available, CO restricted, NY under order. Fernhollow: NJ and CO
    available. The other 97 of the 2 x 51 = 102 pairs are unknown. Each known status is
    published by the state's fictional regulator of the catalog fixture."""

    def list_venue_keys(self) -> list[str]:
        return list(VENUES)

    def get_status(self, venue_key: str, state: str | None) -> VenueStateStatus:
        code = normalize_state(state)
        now = self.now()
        entry = VENUE_STATUSES.get((venue_key, code or ""))
        if code is None or entry is None:
            return VenueStateStatus.unknown(self.name, now, venue_key=venue_key, state=code)
        regulator = REGULATORS[code]
        return VenueStateStatus(
            **self._prov(f"fix:venue-status:{venue_key}:{code}", now),
            venue_key=venue_key,
            state=code,
            status=entry.status,
            source=regulator.name,
            source_ref=entry.reference,
            as_of=self._midnight(regulator.checked_days_ago),
        )

    def status_matrix(self) -> list[VenueStateStatus]:
        return [self.get_status(key, state) for key in VENUES for state in US_STATE_CODES]


# -------------------------------------------------------------- slip reader
SOURCE_SLIP_READER = "fixture slip reader (synthetic)"
#: The three fixture images and the slip each holds: the text of fixture slips
#: ``single-01``, ``parlay-02`` and ``same_game-01`` (``data/fixtures/check_my_bet``; a
#: test checks they are equal).
SLIP_IMAGE_TEXTS: dict[int, tuple[str, ...]] = {
    1: ("Bet slip", "Port Sable Lanterns +5.5 -110 vs Emberton Cinders"),
    2: (
        "Parlay (2 legs)",
        "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)",
        "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)",
        "Stake $10",
        "Book: Northline",
    ),
    3: (
        "Frostholm Glaciers ML -127 (vs Stonewick Gantries)",
        "Gantries/Glaciers Over 5.5 -108",
    ),
}


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def slip_image(n: int) -> bytes:
    """A 16 x 16 grayscale PNG whose pixels hold ``n``: a synthetic stand-in for a
    screenshot (images 1 to 3 are the fixture slips)."""
    header = struct.pack(">IIBBBBB", 16, 16, 8, 0, 0, 0, 0)
    rows = b"".join(b"\x00" + bytes((n + y * 16 + x) % 256 for x in range(16)) for y in range(16))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(rows))
        + _png_chunk(b"IEND", b"")
    )


class FixtureSlipReader(_Fixture):
    """Reads exactly the three fixture images; every other image is unknown."""

    def __init__(self, sports: SyntheticProvider) -> None:
        super().__init__(sports)
        self._known = {
            hashlib.sha256(slip_image(n)).hexdigest(): lines
            for n, lines in SLIP_IMAGE_TEXTS.items()
        }

    def read_slip(self, image: bytes, media_type: str) -> SlipReading | None:
        digest = hashlib.sha256(image).hexdigest()
        lines = self._known.get(digest)
        if lines is None or media_type != "image/png":
            return None
        now = self.now()
        return SlipReading(
            **self._prov(digest, now),
            media_type="image/png",
            lines=list(lines),
            source=SOURCE_SLIP_READER,
            as_of=now,
        )
