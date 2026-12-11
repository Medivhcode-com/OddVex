"""Shared set-up for the open scorecard tests (F12).

Everything is synthetic: a :class:`Desk` provider whose games, statuses, quotes and final
scores the test sets by hand, over the synthetic provider's fictional teams and sportsbooks
(northline, cardinal, summit, blueharbor, kestrel, oldmill). The archive is captured with
P0.1's real ``capture_pass`` at chosen clocks and the scorecards are built with the real
builder, so every expected number can be worked out by hand from the quotes set here.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from oddvex_api.archive.capture import PassReport, capture_pass
from oddvex_api.archive.guard import install_archive_guard
from oddvex_api.config import Settings
from oddvex_api.db import (
    Base,
    ScorecardGame,
    ScorecardRecord,
    ScorecardSeries,
    make_engine,
    make_session_factory,
)
from oddvex_api.flags import service as flags
from oddvex_api.provenance import codecs
from oddvex_api.provenance.records import Recorder
from oddvex_api.providers import Event, OddsOutcome, OddsSnapshot, Player, PropOffer, Score
from oddvex_api.scorecards import builder
from oddvex_api.scorecards.builder import GameRow, PassResult, ScoredFlag

from .conftest import SettingsFactory
from .fakes import ControlledProvider, Quote, moneyline, spread, total
from .provenance_support import Case as ProvenanceCase

#: The clock of the first builder pass (the series begins here).
T0 = datetime(2026, 3, 20, 12, 0, tzinfo=UTC)
#: Every capture interval the scenarios use.
STEP = timedelta(seconds=360)
MARKETS = ("moneyline", "spread", "total")

__all__ = ["moneyline", "spread", "total"]


class Desk(ControlledProvider):
    """A schedule the test controls completely: its games, their status and start, each
    market's quotes (age in seconds at the provider clock) and the final score. No prop
    offers. ``lookups`` counts ``get_event`` calls; ``odds_broken`` makes ``get_odds``
    raise, as a builder that read the live provider would then fail."""

    def __init__(self, now: datetime = T0) -> None:
        super().__init__(now=now)
        self.teams = [team.id for team in super().list_teams("nba")]
        self.games: dict[str, Event] = {}
        self.desk_quotes: dict[tuple[str, str], list[Quote]] = {}
        self.lookups: list[str] = []
        self.odds_broken = False
        self.serial = 0

    # ------------------------------------------------------------- building
    def add_game(self, start: datetime, *, league: str = "nba", markets: Any = MARKETS) -> str:
        self.serial += 1
        event_id = f"card_game_{self.serial}"
        home, away = (
            self.teams[(2 * self.serial) % len(self.teams)],
            self.teams[(2 * self.serial + 1) % len(self.teams)],
        )
        self.games[event_id] = Event(
            provider="test",
            provider_id=event_id,
            fetched_at=self.current,
            id=event_id,
            league=league,
            home_team_id=home,
            away_team_id=away,
            start_time=start,
            status="upcoming",
            markets=list(markets),
        )
        return event_id

    def quote(self, event_id: str, market: str, quotes: list[Quote]) -> None:
        self.desk_quotes[(event_id, market)] = quotes

    def set_status(self, event_id: str, status: str, **update: Any) -> None:
        self.games[event_id] = self.games[event_id].model_copy(update={"status": status, **update})

    def go_live(self, event_id: str) -> None:
        self.set_status(event_id, "live", score=Score(home=0, away=0), score_updated_at=None)

    def finish(self, event_id: str, home: int, away: int) -> None:
        self.set_status(event_id, "final", score=Score(home=home, away=away))

    def final_without_score(self, event_id: str) -> None:
        self.set_status(event_id, "final", score=None)

    # ---------------------------------------------------------- the provider
    def list_events(
        self, league: str | None = None, status: str | None = None, on_date: date | None = None
    ) -> list[Event]:
        return [
            e
            for e in self.games.values()
            if (league is None or e.league == league) and (status is None or e.status == status)
        ]

    def get_event(self, event_id: str) -> Event | None:
        self.lookups.append(event_id)
        return self.games.get(event_id)

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        if self.odds_broken:
            raise ConnectionError("the builder must not read live odds")
        return [
            OddsSnapshot(
                provider="test",
                provider_id=f"{event_id}:{market}:{book}",
                fetched_at=self.current,
                event_id=event_id,
                market=market,
                sportsbook_id=book,
                status=status,  # type: ignore[arg-type]
                last_updated=self.current - timedelta(seconds=age),
                outcomes=[
                    OddsOutcome(key=key, name=key.title(), line=line, price_american=price)
                    for key, line, price in outcomes
                ],
            )
            for book, status, age, outcomes in self.desk_quotes.get((event_id, market), [])
        ]

    def list_players(
        self, league: str | None = None, team_id: str | None = None, query: str | None = None
    ) -> list[Player]:
        return []

    def get_prop_offers(self, player_id: str, market: str | None = None) -> list[PropOffer]:
        return []


@dataclass
class ScoreEnv:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    desk: Desk
    passes: list[PassResult] = field(default_factory=list)

    def capture(self, at: datetime) -> PassReport:
        """Move the clock to ``at`` and run one capture pass of the archive."""
        self.desk.current = at
        return capture_pass(self.engine, self.desk, self.settings, force=True)

    def build(self, at: datetime | None = None, settings: Settings | None = None) -> PassResult:
        """One builder pass, as the worker runs it."""
        if at is not None:
            self.desk.current = at
        result = builder.run_pass(
            self.engine, settings or self.settings, lambda: self.desk, self.desk.name
        )
        self.passes.append(result)
        return result

    def build_all(self, at: datetime | None = None, limit: int = 50) -> list[PassResult]:
        """Builder passes until one writes nothing."""
        done = []
        for _ in range(limit):
            result = self.build(at)
            done.append(result)
            wrote = (
                result.scored
                + result.archive_pruned
                + result.errors
                + result.no_live_capture
                + result.listed_upcoming
            )
            if not wrote:
                break
        return done

    def set_flag(self, key: str, enabled: bool) -> None:
        with self.session_factory() as db:
            flags.set_flag(db, key, enabled)
            db.commit()


def make_score_env(settings: Settings) -> ScoreEnv:
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    install_archive_guard()
    env = ScoreEnv(settings, engine, make_session_factory(engine), Desk())
    env.set_flag("snapshot_archive", True)
    env.set_flag("open_scorecards", True)
    return env


@pytest.fixture
def score_env(make_settings: SettingsFactory) -> Iterator[ScoreEnv]:
    env = make_score_env(make_settings())
    yield env
    env.engine.dispose()


# ------------------------------------------------------------------ reading rows
def rows_of(session: Session, model: type[Any], **where: Any) -> list[Any]:
    statement = select(model).order_by(model.id)
    for name, value in where.items():
        statement = statement.where(getattr(model, name) == value)
    return list(session.scalars(statement))


def row_dict(row: Any) -> dict[str, Any]:
    """Every column of a row, as canonical JSON-ready values."""
    out: dict[str, Any] = {}
    for column in row.__table__.columns:
        value = getattr(row, column.key)
        out[column.key] = codecs.iso(value) if isinstance(value, datetime) else value
    return out


def snapshot_tables(session: Session) -> dict[str, list[dict[str, Any]]]:
    return {
        model.__tablename__: [row_dict(r) for r in rows_of(session, model)]
        for model in (ScorecardSeries, ScorecardGame, ScorecardRecord)
    }


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


# ------------------------------------------------------------------ scenarios
def two_game_scenario(env: ScoreEnv) -> tuple[str, str, datetime]:
    """The scenario of "Done when" 1: two NBA games starting at ``S``, captured at S-18,
    S-12 and S-6 minutes (pregame) and S+2 minutes (in progress), then final. Returns
    (game A, game B, S). Quotes are 30 s old at every capture.

    Game A:

    * moneyline, first capture only: summit home +105 against northline and cardinal at
      -110/-110 (no-vig 0.5 each), so home is flagged at summit, consensus 0.5, edge
      0.025. Gone by the second capture (all -110/-110).
    * spread, second capture: blueharbor -3.5 at -125/+105 against northline and cardinal
      at -3.5 -110/-110: the away side (+3.5) is flagged at blueharbor, consensus 0.5,
      edge 0.025. Third capture: every book moves to -4.5 with the same prices, so away
      +4.5 is flagged again, a second record; the -3.5 group is not quoted at the close.
    * final 100 to 98: home wins by 2, so away +3.5 and +4.5 both win (graded with -3.5,
      the group key, away would lose).

    Game B: total 210.5, third capture only: kestrel over +110/-130 against northline and
    cardinal at -110/-110: over flagged at kestrel, consensus 0.5, edge 0.05. Final 118 to
    110 (228): over wins.
    """
    desk = env.desk
    start = T0 + timedelta(hours=2)
    a = desk.add_game(start)
    b = desk.add_game(start)
    env.build(T0)  # the series begins before either game is captured
    even = moneyline(-110, -110)
    plan: list[tuple[datetime, dict[tuple[str, str], list[Quote]]]] = [
        (
            start - 3 * STEP,
            {
                (a, "moneyline"): [
                    ("northline", "open", 30, even),
                    ("cardinal", "open", 30, even),
                    ("summit", "open", 30, moneyline(105, -125)),
                ],
                (a, "spread"): [
                    ("northline", "open", 30, spread(-3.5)),
                    ("cardinal", "open", 30, spread(-3.5)),
                    ("blueharbor", "open", 30, spread(-3.5)),
                ],
            },
        ),
        (
            start - 2 * STEP,
            {
                (a, "moneyline"): [
                    ("northline", "open", 30, even),
                    ("cardinal", "open", 30, even),
                    ("summit", "open", 30, even),
                ],
                (a, "spread"): [
                    ("northline", "open", 30, spread(-3.5)),
                    ("cardinal", "open", 30, spread(-3.5)),
                    ("blueharbor", "open", 30, spread(-3.5, -125, 105)),
                ],
            },
        ),
        (
            start - STEP,
            {
                (a, "moneyline"): [
                    ("northline", "open", 30, moneyline(-120, 100)),
                    ("cardinal", "open", 30, moneyline(-115, -105)),
                    ("summit", "open", 30, moneyline(-118, -102)),
                ],
                (a, "spread"): [
                    ("northline", "open", 30, spread(-4.5)),
                    ("cardinal", "open", 30, spread(-4.5)),
                    ("blueharbor", "open", 30, spread(-4.5, -125, 105)),
                ],
                (b, "total"): [
                    ("northline", "open", 30, total(210.5)),
                    ("cardinal", "open", 30, total(210.5)),
                    ("kestrel", "open", 30, total(210.5, 110, -130)),
                ],
            },
        ),
    ]
    desk.quote(
        a,
        "total",
        [("northline", "open", 30, total(220.5)), ("cardinal", "open", 30, total(220.5))],
    )
    for at, quotes in plan:
        for key, value in quotes.items():
            desk.quote(key[0], key[1], value)
        env.capture(at)
    desk.go_live(a)
    desk.go_live(b)
    env.capture(start + timedelta(seconds=120))
    desk.finish(a, 100, 98)
    desk.finish(b, 118, 110)
    env.capture(start + timedelta(seconds=480))
    return a, b, start


def hand_flag(
    market: str,
    keys: str,
    outcome: str,
    group_line: float | None,
    flagged: list[Quote],
    closing: list[Quote] | None,
    final: tuple[int, int] | None,
    at: datetime,
) -> dict[str, Any]:
    """A ``flag`` input built by hand (quotes 30 s old at ``at``; the close 6 min later)."""

    def quotes(rows: list[Quote], now: datetime) -> list[list[Any]]:
        return [
            [book, status, codecs.iso(now - timedelta(seconds=age)), [list(o) for o in outs]]
            for book, status, age, outs in rows
        ]

    def clock(now: datetime) -> dict[str, Any]:
        return {
            "now": codecs.iso(now),
            "threshold_status": "upcoming",
            "stale_after_seconds": 900,
            "score_updated_at": None,
        }

    close_at = at + STEP
    return {
        "market": market,
        "keys": keys,
        "outcome": outcome,
        "group_line": group_line,
        "flagged": {
            "captured_at": codecs.iso(at),
            "quotes": quotes(flagged, at),
            "clock": clock(at),
        },
        "closing": None
        if closing is None
        else {
            "captured_at": codecs.iso(close_at),
            "quotes": quotes(closing, close_at),
            "clock": clock(close_at),
        },
        "final": None if final is None else {"home": final[0], "away": final[1]},
    }


def fixture_series(
    session: Session,
    provider_name: str = "synthetic",
    teams: tuple[str, str] = ("team_nba_home", "team_nba_away"),
    origin: datetime = T0,
    now: datetime | None = None,
) -> ScorecardSeries:
    """A series of 64 records over 34 games, written through the builder's own writer
    from hand-built ``flag`` inputs (committed). Every summary figure is non-null: 34 games
    have a decided home-moneyline record at consensus 0.5 (one calibration bin, at least
    30 records in at least 30 games), most with a close. Two games carry several records
    (clustering), and the set includes each closing reason and records without a result.

    The series begins at ``origin`` and its flags follow it; every record is computed at
    ``now`` (two days after ``origin`` unless given: P0.2's cases give their frozen clock)."""
    from oddvex_api.scorecards.signals import VALUE_FLAGS

    now = now or origin + timedelta(days=2)
    series = builder.current_series(session, VALUE_FLAGS, provider_name, origin)
    assert series is not None
    recorder = Recorder(now)
    even = moneyline(-110, -110)
    for g in range(34):
        at = origin + timedelta(hours=1, minutes=g)
        price = 105 if g % 3 else 110
        flagged = [
            ("northline", "open", 30, even),
            ("cardinal", "open", 30, even),
            ("summit", "open", 30, moneyline(price, -130)),
        ]
        close_home = (-105, -115) if g % 2 else (-120, 100)
        closing: list[Quote] | None = [
            ("northline", "open", 30, moneyline(*close_home)),
            ("cardinal", "open", 30, moneyline(*close_home)),
        ]
        if g == 5:
            closing = None
        final = (100 + g % 2, 99) if g % 4 else (95, 99)
        inputs = [hand_flag("moneyline", "home|away", "home", None, flagged, closing, final, at)]
        if g in (1, 2):
            for extra in range(1, 16):
                line = -1.5 - extra
                spread_closing: list[Quote] | None = [
                    ("northline", "open", 30, spread(line)),
                    ("cardinal", "open", 30, spread(line)),
                    ("summit", "open", 30, spread(line)),
                ]
                if extra == 3:
                    spread_closing = [("northline", "open", 30, spread(line - 1))]
                if extra == 4:
                    spread_closing = [("northline", "open", 30, spread(line))]
                inputs.append(
                    hand_flag(
                        "spread",
                        "home|away",
                        "away",
                        line,
                        [
                            ("northline", "open", 30, spread(line)),
                            ("cardinal", "open", 30, spread(line)),
                            ("summit", "open", 30, spread(line, -125, 105)),
                        ],
                        spread_closing,
                        None if extra == 7 else final,
                        at,
                    )
                )
        scored = []
        for flag in inputs:
            outputs, record = recorder.run("scorecard.value_flag", "flag", flag)
            assert record is not None
            scored.append(
                ScoredFlag(
                    flag["market"],
                    flag["outcome"].title(),
                    datetime.fromisoformat(flag["flagged"]["captured_at"]),
                    outputs,
                    record,
                )
            )
        start = at + timedelta(minutes=30)
        builder.append_scored_game(
            session,
            series,
            GameRow(
                event_id=f"fixture_game_{g}",
                league="nba",
                home_team_id=teams[0],
                away_team_id=teams[1],
                start_time=start,
                status="scored",
                first_captured_at=at - timedelta(hours=10),
                scored_at=now + timedelta(minutes=g),
                closing_captured_at=None if closing is None else at + STEP,
                captures_read=100,
                outcome_checks=600,
                outcome_abstentions=150,
                final_home=final[0],
                final_away=final[1],
            ),
            scored,
        )
        session.commit()
    return series


#: The moneyline of :func:`simple_game`: summit's home +105 is flagged against two books
#: at -110/-110 (consensus 0.5, edge 0.025).
FLAGGED_MONEYLINE: list[Quote] = [
    ("northline", "open", 30, moneyline(-110, -110)),
    ("cardinal", "open", 30, moneyline(-110, -110)),
    ("summit", "open", 30, moneyline(105, -125)),
]


def simple_game(
    env: ScoreEnv,
    start: datetime,
    final: tuple[int, int] | None = (100, 98),
    quotes: list[Quote] | None = None,
    captures: int = 3,
) -> str:
    """One game captured ``captures`` times before ``start`` (every ``STEP``), once in
    progress 2 minutes after it, then made final (when ``final`` is given) and captured
    once more, so it is out of scope and ready."""
    desk = env.desk
    game = desk.add_game(start)
    desk.quote(game, "moneyline", quotes if quotes is not None else FLAGGED_MONEYLINE)
    for k in range(captures, 0, -1):
        env.capture(start - k * STEP)
    desk.go_live(game)
    env.capture(start + timedelta(seconds=120))
    if final is not None:
        desk.finish(game, *final)
    env.capture(start + timedelta(seconds=480))
    return game


def tiny_series(session: Session, provider_name: str) -> int:
    """A series of the current versions holding one game with one record (committed),
    written through the builder's own writer; returns the series id."""
    from oddvex_api.scorecards.signals import VALUE_FLAGS

    series = builder.current_series(session, VALUE_FLAGS, provider_name, T0)
    assert series is not None
    flag = hand_flag(
        "moneyline", "home|away", "home", None, FLAGGED_MONEYLINE, FLAGGED_MONEYLINE, (100, 98), T0
    )
    outputs, record = Recorder(T0 + timedelta(days=1)).run("scorecard.value_flag", "flag", flag)
    assert record is not None
    builder.append_scored_game(
        session,
        series,
        GameRow(
            event_id="tiny_game_1",
            league="nba",
            home_team_id="team_nba_home",
            away_team_id="team_nba_away",
            start_time=T0 + timedelta(hours=1),
            status="scored",
            first_captured_at=T0 - timedelta(hours=10),
            scored_at=T0 + timedelta(days=1),
            closing_captured_at=T0 + STEP,
            captures_read=3,
            outcome_checks=6,
            final_home=100,
            final_away=98,
        ),
        [ScoredFlag("moneyline", "Home", T0, outputs, record)],
    )
    session.commit()
    return series.id


# ------------------------------------------------------------------ the golden fixture
#: The P0.1 horizon of the golden fixture: its long game is captured for more than the
#: default 36 hours before its start (a game moved to a later start does the same).
GOLDEN_HORIZON_HOURS = 48
#: Pregame captures of the golden fixture's long game: more than MAX_CAPTURES_PER_GAME.
GOLDEN_LONG_CAPTURES = 365


def golden_settings(database_url: str) -> Settings:
    """The settings of the golden fixture (the test and ``pin_method_vectors.py --builder``
    use the same)."""
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        env="test",
        database_url=database_url,
        rate_limit_enabled=False,
        log_level="WARNING",
        snapshot_horizon_hours=GOLDEN_HORIZON_HOURS,
    )


def _even_books(quotes: list[tuple[str, float | None, int]], *books: str) -> list[Quote]:
    return [(book, "open", 30, quotes) for book in books]


def golden_fixture(env: ScoreEnv) -> None:
    """A fixed scenario for the builder digest, run through P0.1's real capture and the
    real builder. It covers, in four regions of the provider clock:

    * game 1: a moneyline flag present only at the first capture and gone by the close; an
      away spread flagged at -3.5 and again after the line moved to -4.5 (a second record;
      the -3.5 group is not quoted at the close);
    * game 2: a capture after the start that still reads ``upcoming`` (not pregame: a total
      flag that appears only there is not recorded), and a moneyline flag with one book
      left at the close (``too_few_books_at_close``);
    * game 3: an archive gap of 1,440 s between two pregame captures (counted), and an in
      progress capture 1,000 s after the last pregame one (``no_closing_capture``);
    * game 4: 365 pregame captures, so the oldest 5 are counted and not read (a flag only
      in those is not recorded), and 30 first flags on moving spread lines, so 6 are over
      the per-game cap of 24.
    """
    desk = env.desk
    env.build(T0)  # the series begins before any game is captured
    start = T0 + timedelta(hours=2)
    g1 = desk.add_game(start)
    g2 = desk.add_game(start)
    even = moneyline(-110, -110)
    nc = ("northline", "cardinal")
    desk.quote(g1, "total", _even_books(total(220.5), *nc))
    desk.quote(g2, "spread", _even_books(spread(-2.5), *nc))
    plan: list[tuple[datetime, dict[tuple[str, str], list[Quote]]]] = [
        (
            start - 3 * STEP,
            {
                (g1, "moneyline"): [
                    *_even_books(even, *nc),
                    ("summit", "open", 30, moneyline(105, -125)),
                ],
                (g1, "spread"): _even_books(spread(-3.5), *nc, "blueharbor"),
                (g2, "moneyline"): [
                    *_even_books(even, *nc),
                    ("kestrel", "open", 30, moneyline(110, -130)),
                ],
                (g2, "total"): _even_books(total(210.5), *nc, "kestrel"),
            },
        ),
        (
            start - 2 * STEP,
            {
                (g1, "moneyline"): _even_books(even, *nc, "summit"),
                (g1, "spread"): [
                    *_even_books(spread(-3.5), *nc),
                    ("blueharbor", "open", 30, spread(-3.5, -125, 105)),
                ],
            },
        ),
        (
            start - STEP,
            {
                (g1, "spread"): [
                    *_even_books(spread(-4.5), *nc),
                    ("blueharbor", "open", 30, spread(-4.5, -125, 105)),
                ],
                (g2, "moneyline"): [("northline", "open", 30, even)],
            },
        ),
    ]
    for at, quotes in plan:
        for (event_id, market), value in quotes.items():
            desk.quote(event_id, market, value)
        env.capture(at)
    desk.go_live(g1)
    # game 2's status lags: still upcoming 60 s after its start, with a total flag only here
    desk.quote(
        g2,
        "total",
        [*_even_books(total(210.5), *nc), ("kestrel", "open", 30, total(210.5, 120, -140))],
    )
    env.capture(start + timedelta(seconds=60))
    desk.go_live(g2)
    env.capture(start + timedelta(seconds=420))
    desk.finish(g1, 100, 98)
    desk.finish(g2, 97, 104)
    env.capture(start + timedelta(seconds=780))

    # game 3: a gap between pregame captures, and a late first capture in progress
    start3 = T0 + timedelta(hours=6)
    g3 = desk.add_game(start3)
    desk.quote(
        g3, "moneyline", [*_even_books(even, *nc), ("oldmill", "open", 30, moneyline(105, -125))]
    )
    desk.quote(g3, "total", _even_books(total(205.5), *nc, "summit"))
    for at in (start3 - 7 * STEP, start3 - 6 * STEP, start3 - 2 * STEP, start3 - STEP):
        env.capture(at)
    desk.go_live(g3)
    env.capture(start3 - STEP + timedelta(seconds=1000))
    desk.finish(g3, 3, 2)
    env.capture(start3 - STEP + timedelta(seconds=1360))

    # game 4: more pregame captures than are read, and more first flags than are kept
    first = T0 + timedelta(hours=10)
    start4 = first + GOLDEN_LONG_CAPTURES * STEP
    g4 = desk.add_game(start4)
    desk.quote(g4, "total", _even_books(total(230.5), *nc, "kestrel"))
    for k in range(GOLDEN_LONG_CAPTURES):
        if k == 0:  # a flag only in a capture that is not read
            desk.quote(
                g4,
                "moneyline",
                [*_even_books(even, *nc), ("summit", "open", 30, moneyline(110, -130))],
            )
        elif k == 1:
            desk.quote(g4, "moneyline", _even_books(even, *nc, "summit"))
        if 300 <= k < 330:
            line = -1.5 - (k - 300)
            desk.quote(
                g4,
                "spread",
                [
                    *_even_books(spread(line), *nc),
                    ("blueharbor", "open", 30, spread(line, -125, 105)),
                ],
            )
        elif k == 330:
            desk.quote(g4, "spread", _even_books(spread(-31.5), *nc, "blueharbor"))
        env.capture(first + k * STEP)
    desk.go_live(g4)
    env.capture(start4 + timedelta(seconds=120))
    desk.finish(g4, 110, 120)
    env.capture(start4 + timedelta(seconds=480))
    env.build_all()


def golden_output(session: Session) -> dict[str, Any]:
    """What the builder digest covers: the rule constants and every game and record row
    the builder wrote (ids, ``scored_at`` and ``record`` included; all from the provider
    clock)."""
    from oddvex_api.scorecards import signals

    constants = {
        name: getattr(signals, name)
        for name in (
            "MAX_RECORDS_PER_GAME",
            "MAX_CAPTURES_PER_GAME",
            "CLOSING_MAX_GAP_SECONDS",
            "FINAL_WAIT_HOURS",
            "CANDIDATE_WINDOW_HOURS",
            "MAX_SERIES_RECORDS",
            "MAX_SERIES_GAMES",
            "MAX_SERIES",
            "MIN_RETENTION_DAYS",
            "MARKETS",
        )
    }
    tables = snapshot_tables(session)
    return {
        "constants": json.loads(canonical(constants)),
        "scorecard_games": tables["scorecard_games"],
        "scorecard_records": tables["scorecard_records"],
    }


def builder_key() -> str:
    """``value_flags:s<signal>:c<scoring>:r<rules>`` of the current versions."""
    from oddvex_api.scorecards.signals import VALUE_FLAGS

    s, c = builder.versions_of(VALUE_FLAGS)
    return f"value_flags:s{s}:c{c}:r{VALUE_FLAGS.rules_version}"


# ------------------------------------------------------------- P0.2's harness
#: F12's two in-scope operations as P0.2 cases (``test_provenance_done_when.py`` sends
#: them with the other bound cases). They are not ``BASELINE_CASES``: those bodies and
#: statements were pinned from the code before P0.2, which had no scorecard. The series id
#: is filled in by :func:`seed_provenance_cases`, as a tracker case's bet ids are.
PROVENANCE_CASES = [
    ProvenanceCase(
        "scorecard_series",
        "get_scorecard_series",
        path="/v1/scorecards/value_flags/series/{scorecard_series}",
    ),
    ProvenanceCase(
        "scorecard_records",
        "list_scorecard_records",
        path="/v1/scorecards/value_flags/series/{scorecard_series}/records",
        params={"limit": 100},
    ),
]


def seed_provenance_cases(client: Any, accounts: Any, now: datetime) -> None:
    """Turn ``open_scorecards`` on in ``client``'s app and write :func:`fixture_series` for
    its provider, every record computed at ``now`` (P0.2's frozen clock), so the stored
    calls' times are the fixture's. Synthetic NBA teams, so the events carry real names."""
    state = client.app.state
    with state.session_factory() as db:
        flags.set_flag(db, "open_scorecards", True)
        db.commit()
        series = fixture_series(
            db,
            state.provider.name,
            ("team_nba_hct", "team_nba_irv"),
            origin=now - timedelta(days=3),
            now=now,
        )
        accounts.bets["scorecard_series"] = str(series.id)
