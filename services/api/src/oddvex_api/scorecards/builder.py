"""The open scorecard builder (F12): the only code that inserts scorecard rows.

One pass (``scripts/build_scorecards.py``, every worker turn):

1. Gates (:func:`check_gates`): the ``open_scorecards`` flag, the ``snapshot_archive``
   flag, the archive's retention (at least ``MIN_RETENTION_DAYS``), and the back-off when
   the archive's last two odds captures were more than :func:`backoff_limit_seconds` apart
   (half of P0.1's gap limit). The builder then builds again in the turns after the next
   shorter interval; when no interval of the last ``BACKOFF_ALERT_HOURS`` was shorter, no
   pass has built in that time and the pass exits ``BACKOFF_EXIT_CODE``
   (:func:`backed_off_since`). Nothing here builds the provider.
2. The current series of the signal (:func:`current_series`), refused when the signal and
   scoring versions disagree (:class:`SeriesVersionMismatch`) or the signal already has
   ``MAX_SERIES`` series; nothing is built into a full series.
3. The queue (:func:`build`), sorted from the archive alone before any provider call:
   games still upcoming long after their start are written ``no_live_capture`` at the
   deadline without a lookup; games past the deadline leave the queue on their one
   lookup; the rest rotate. At most ``MAX_FINAL_LOOKUPS_PER_PASS`` lookups, and at most
   ``MAX_GAMES_PER_PASS`` game scored.
4. :func:`score_game` reads every price through P0.1's :class:`ArchiveView` and
   :func:`board_at`, never the live provider's odds, and writes the game and its records
   with :func:`append_scored_game` in one transaction.

Every transaction that inserts takes ``pg_advisory_xact_lock(SCORECARD_WRITE_LOCK)`` on
PostgreSQL right before its first insert (SQLite's write lock does the same from the first
insert), so ids are assigned in commit order: the API's read bound (the largest game id)
is then exact.
"""

from __future__ import annotations

import itertools
import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..archive import capture as archive_capture
from ..archive.view import (
    ArchiveView,
    EventSpan,
    board_at,
    event_captures,
    latest_odds_capture,
    odds_run_times,
    recent_event_spans,
    reduced_until,
)
from ..config import Settings
from ..db import ScorecardGame, ScorecardRecord, ScorecardSeries
from ..flags import service as flags
from ..provenance import codecs, registry
from ..provenance.records import Recorder
from ..providers import Event, Score, Sportsbook, SportsDataProvider
from ..quant import market as quant_market
from ..quant.errors import QuantError
from . import signals as rules
from .signals import Signal

logger = logging.getLogger(__name__)

#: ``pg_advisory_xact_lock`` key taken by every transaction that inserts scorecard rows
#: (89 for MED-89; the archive's pass lock is 72001).
SCORECARD_WRITE_LOCK = 89001

OFF_MESSAGE = "Open scorecards are off; nothing built."
ARCHIVE_OFF_MESSAGE = "The snapshot archive is off; nothing built."

GAME_STATUSES: tuple[str, ...] = (
    "scored",
    "archive_pruned",
    "error",
    "no_live_capture",
    "listed_upcoming",
)


class SeriesVersionMismatch(RuntimeError):
    """The current scoring method does not embed the current signal method version."""


# ------------------------------------------------------------------ the result
@dataclass
class PassResult:
    """What one pass did, for the script's single line and its exit status."""

    exit_code: int = 0
    message: str | None = None
    scored: int = 0
    records: int = 0
    archive_pruned: int = 0
    no_live_capture: int = 0
    listed_upcoming: int = 0
    errors: int = 0
    waiting: int = 0
    lookups: int = 0
    series_id: int | None = None
    #: The archive's latest odds capture interval in seconds (three worker turns while the
    #: loop keeps P0.1's pace), so the worker log shows the loop's pace.
    capture_interval: float | None = None

    def line(self) -> str:
        if self.message is not None:
            return self.message
        pace = (
            ""
            if self.capture_interval is None
            else f" Latest odds capture interval {self.capture_interval:.0f} s."
        )
        return (
            f"Open scorecards: {self.scored} game(s) scored, {self.records} record(s) written, "
            f"{self.archive_pruned} pruned, {self.no_live_capture} no live capture, "
            f"{self.listed_upcoming} listed upcoming, {self.errors} error(s), "
            f"{self.waiting} game(s) waiting.{pace}"
        )


# ------------------------------------------------------------------ the writer
@dataclass(frozen=True)
class GameRow:
    """Every column of one ``scorecard_games`` row but its ids and record count."""

    event_id: str
    league: str
    home_team_id: str
    away_team_id: str
    start_time: datetime
    status: str
    first_captured_at: datetime
    scored_at: datetime
    error: str | None = None
    closing_captured_at: datetime | None = None
    captures_read: int = 0
    captures_skipped: int = 0
    capture_gaps: int = 0
    outcome_checks: int = 0
    outcome_abstentions: int = 0
    over_cap: int = 0
    flag_errors: int = 0
    final_home: int | None = None
    final_away: int | None = None


@dataclass(frozen=True)
class ScoredFlag:
    """One record to write: the stored method's outputs and record, and its labels."""

    market: str
    outcome_name: str
    flagged_at: datetime
    outputs: dict[str, Any]
    record: dict[str, Any]


def write_lock(session: Session) -> None:
    """Serialize scorecard inserts (module docstring). A no-op on SQLite, where the
    database write lock taken by the first insert already does it."""
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SCORECARD_WRITE_LOCK})


def append_scored_game(
    session: Session, series: ScorecardSeries, game: GameRow, flags_: Sequence[ScoredFlag]
) -> ScorecardGame:
    """Insert one game row and its records (not committed). Every record's method and
    version must be the series'; the columns are copies of the record's outputs."""
    if game.status not in GAME_STATUSES:
        raise ValueError(f"unknown game status {game.status}")
    if flags_ and game.status != "scored":
        raise ValueError("only a scored game has records")
    for flag in flags_:
        record = flag.record
        if (
            record.get("method") != series.scoring_method
            or record.get("version") != series.scoring_version
            or record.get("outputs") != flag.outputs
        ):
            raise AssertionError(
                f"record {record.get('method')}@{record.get('version')} written to a series "
                f"of {series.scoring_method}@{series.scoring_version}"
            )
    write_lock(session)
    row = ScorecardGame(
        series_id=series.id,
        record_count=len(flags_),
        **{name: getattr(game, name) for name in GameRow.__dataclass_fields__},
    )
    session.add(row)
    session.flush()
    for flag in flags_:
        out = flag.outputs
        session.add(
            ScorecardRecord(
                series_id=series.id,
                game_id=row.id,
                event_id=game.event_id,
                league=game.league,
                market=flag.market,
                outcome_key=out["outcome_key"],
                outcome_name=flag.outcome_name[:80],
                sportsbook_id=out["book_key"],
                flagged_at=flag.flagged_at,
                consensus_probability=out["consensus_probability"],
                edge=out["edge"],
                clv=out["clv"],
                closing_reason=out["closing_reason"],
                result=out["result"],
                record=flag.record,
            )
        )
    session.flush()
    return row


# ------------------------------------------------------------------ the series
def versions_of(signal: Signal) -> tuple[int, int]:
    """(signal version, scoring version) now current, refused when they disagree."""
    s = registry.CURRENT.get(signal.signal_method)
    c = registry.CURRENT.get(signal.scoring_method)
    if s is None or c is None or signal.signal_version_of.get(c) != s:
        raise SeriesVersionMismatch(
            f"{signal.scoring_method}@{c} does not embed {signal.signal_method}@{s}: "
            "register a matching scoring version"
        )
    return s, c


def find_series(
    session: Session, signal: Signal, provider_name: str, s: int, c: int
) -> ScorecardSeries | None:
    return session.scalars(
        select(ScorecardSeries).where(
            ScorecardSeries.signal == signal.key,
            ScorecardSeries.provider == provider_name,
            ScorecardSeries.signal_version == s,
            ScorecardSeries.scoring_version == c,
            ScorecardSeries.rules_version == signal.rules_version,
        )
    ).first()


def current_series(
    session: Session, signal: Signal, provider_name: str, now: datetime
) -> ScorecardSeries | None:
    """The series of the current versions, created (and committed) when missing; ``None``
    when it is missing and the signal already has ``MAX_SERIES`` series."""
    s, c = versions_of(signal)
    found = find_series(session, signal, provider_name, s, c)
    if found is not None:
        return found
    count = session.scalar(
        select(func.count())
        .select_from(ScorecardSeries)
        .where(ScorecardSeries.signal == signal.key)
    )
    if int(count or 0) >= rules.MAX_SERIES:
        return None
    try:
        write_lock(session)
        session.add(
            ScorecardSeries(
                signal=signal.key,
                provider=provider_name,
                signal_method=signal.signal_method,
                signal_version=s,
                scoring_method=signal.scoring_method,
                scoring_version=c,
                rules_version=signal.rules_version,
                started_at=now,
            )
        )
        session.commit()
    except IntegrityError:
        session.rollback()  # a concurrent pass created it
    return find_series(session, signal, provider_name, s, c)


def series_counts(session: Session, series_id: int) -> tuple[int, int]:
    """(records, games) the series holds."""
    records = session.scalar(
        select(func.count())
        .select_from(ScorecardRecord)
        .where(ScorecardRecord.series_id == series_id)
    )
    games = session.scalar(
        select(func.count()).select_from(ScorecardGame).where(ScorecardGame.series_id == series_id)
    )
    return int(records or 0), int(games or 0)


def is_full(records: int, games: int) -> bool:
    """A full series takes no further game, so it never exceeds ``MAX_SERIES_RECORDS``."""
    return (
        records > rules.MAX_SERIES_RECORDS - rules.MAX_RECORDS_PER_GAME
        or games >= rules.MAX_SERIES_GAMES
    )


# ------------------------------------------------------------------ provider
class OneBookOrder:
    """The provider, with ``list_sportsbooks`` read once: one :class:`ArchiveView` per
    capture then costs no provider call. Every other call is delegated."""

    def __init__(self, base: SportsDataProvider) -> None:
        self._base = base
        self.name = base.name
        self.data_mode = base.data_mode
        self._books: list[Sportsbook] | None = None

    def list_sportsbooks(self) -> list[Sportsbook]:
        if self._books is None:
            self._books = self._base.list_sportsbooks()
        return list(self._books)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)


# ------------------------------------------------------------------ the gates
@dataclass(frozen=True)
class Gates:
    """Why this pass builds nothing (``stop``), or ``None``; and the archive's latest odds
    capture interval in seconds, for the pass's line (``None`` before two captures)."""

    stop: PassResult | None
    capture_interval: float | None = None


def check_gates(session: Session, settings: Settings, provider_name: str) -> Gates:
    """The gates of a pass (module docstring, step 1). The flag is read first, alone."""
    if not flags.is_enabled(session, rules.FLAG, settings):
        return Gates(PassResult(message=OFF_MESSAGE))
    if not flags.is_enabled(session, archive_capture.FLAG, settings):
        return Gates(PassResult(message=ARCHIVE_OFF_MESSAGE))
    if settings.snapshot_retention_days < rules.MIN_RETENTION_DAYS:
        return Gates(
            PassResult(
                exit_code=2,
                message=(
                    f"Open scorecards need ODDVEX_SNAPSHOT_RETENTION_DAYS of at least "
                    f"{rules.MIN_RETENTION_DAYS} (it is {settings.snapshot_retention_days}); "
                    "nothing built."
                ),
            )
        )
    limit = backoff_limit_seconds(settings)
    runs = odds_run_times(session, provider_name, 2)
    if len(runs) < 2:
        return Gates(None)
    interval = (runs[0][0] - runs[1][0]).total_seconds()
    if interval <= limit:
        return Gates(None, interval)
    idle_since = backed_off_since(session, provider_name, runs[0][0], limit)
    if idle_since is not None:
        return Gates(
            PassResult(
                exit_code=rules.BACKOFF_EXIT_CODE,
                capture_interval=interval,
                message=(
                    f"Open scorecards: no pass has built since {idle_since:%Y-%m-%d %H:%M} "
                    f"UTC. Every odds capture of the last {rules.BACKOFF_ALERT_HOURS} hours "
                    f"came more than {limit:.0f} s after the one before (the latest "
                    f"{interval:.0f} s), and the builder builds only in the turns after a "
                    "shorter interval. Games wait meanwhile; a game last captured more than "
                    f"{rules.CANDIDATE_WINDOW_HOURS} hours ago is never scored."
                ),
            ),
            interval,
        )
    return Gates(
        PassResult(
            capture_interval=interval,
            message=(
                f"The worker loop is slow (last capture interval {interval:.0f} s, over "
                f"{limit:.0f} s); nothing built this turn."
            ),
        ),
        interval,
    )


def backed_off_since(
    session: Session, provider_name: str, newest: datetime, limit: float
) -> datetime | None:
    """When every odds capture of the ``BACKOFF_ALERT_HOURS`` before ``newest`` came more
    than ``limit`` seconds after the one before, the first capture of that window: every
    pass since then backed off, because a pass builds only while the latest interval is
    within ``limit``. ``None`` when one interval of the window was within it, or the
    archive does not reach back that far. Two statements, at most
    ``BACKOFF_ALERT_MAX_RUNS + 1`` rows."""
    since = newest - timedelta(hours=rules.BACKOFF_ALERT_HOURS)
    window = odds_run_times(session, provider_name, rules.BACKOFF_ALERT_MAX_RUNS, since=since)
    if len(window) >= rules.BACKOFF_ALERT_MAX_RUNS:
        return None
    anchor = odds_run_times(session, provider_name, 1, before=since)
    times = [at for at, _ in anchor] + [at for at, _ in reversed(window)]
    if not anchor or any(
        (newer - older).total_seconds() <= limit for older, newer in itertools.pairwise(times)
    ):
        return None
    return times[1]


def backoff_limit_seconds(settings: Settings) -> float:
    """The capture interval above which a pass builds nothing: half of P0.1's gap limit."""
    return settings.snapshot_max_gap_seconds * rules.BACKOFF_SHARE_OF_MAX_GAP


# ------------------------------------------------------------------ scoring
@dataclass
class _FirstFlag:
    key: tuple[str, float | None, str, str]
    captured_at: datetime
    quotes: list[list[Any]]
    clock: dict[str, Any]
    names: dict[tuple[str, str], str]


@dataclass
class _Tallies:
    captures_read: int = 0
    captures_skipped: int = 0
    capture_gaps: int = 0
    outcome_checks: int = 0
    outcome_abstentions: int = 0


class _Refused(Exception):
    """A game-level refusal: the game is written ``error`` with this code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Busy(Exception):
    """A view did not come back settled: the game is tried again on a later pass."""


def _order(candidate: tuple[float | None, str, str]) -> tuple[float, str, int]:
    line, keys, outcome = candidate
    return (0.0 if line is None else line, keys, keys.split("|").index(outcome))


def _read_capture(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    event_id: str,
    at: datetime,
) -> tuple[dict[str, tuple[list[list[Any]], dict[tuple[str, str], str]]], dict[str, Any]]:
    """Per market, the archived quotes and outcome names at ``at``, and the clock."""
    view = ArchiveView(session, provider, at, settings)
    coverage = view.coverage(event_id)
    if coverage.status != "captured":
        raise _Refused(f"coverage_{coverage.status}")
    board = board_at(view, coverage)
    event = view.get_event(event_id)
    if event is None:
        raise _Refused("coverage_no_event")
    clock = board.clock(event)
    markets: dict[str, tuple[list[list[Any]], dict[tuple[str, str], str]]] = {}
    for market in rules.MARKETS:
        if market not in event.markets:
            continue
        snapshots = view.get_odds(event_id, market)
        names = {(s.sportsbook_id, o.key): o.name for s in snapshots for o in s.outcomes}
        markets[market] = (codecs.quotes(snapshots), names)
    if not view.settled():
        raise _Busy
    return markets, clock


def _rows_before_live(rows: Sequence[Any]) -> tuple[list[Any], Any | None]:
    """(pregame rows, L): L is the first row that is not ``upcoming`` or was captured at
    or after its own start time; the pregame rows are those before it."""
    for index, row in enumerate(rows):
        if row.status != "upcoming" or row.captured_at >= row.start_time:
            return list(rows[:index]), row
    return list(rows), None


def score_game(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    series: ScorecardSeries,
    event_id: str,
    now: datetime,
    final: Score | None,
) -> ScorecardGame | None:
    """Score one game and write it (not committed). ``None`` when a view did not come
    back settled: nothing was written and the game is tried again later."""
    rows = event_captures(session, provider.name, event_id)
    if not rows:
        return None
    last = rows[-1]
    base = GameRow(
        event_id=event_id,
        league=last.league,
        home_team_id=last.home_team_id,
        away_team_id=last.away_team_id,
        start_time=last.start_time,
        status="scored",
        first_captured_at=rows[0].captured_at,
        scored_at=now,
    )
    if reduced_until(session, provider.name, event_id) is not None:
        return append_scored_game(session, series, replace(base, status="archive_pruned"), [])
    pregame, live = _rows_before_live(rows)
    read = pregame[-rules.MAX_CAPTURES_PER_GAME :]
    tallies = _Tallies(captures_read=len(read), captures_skipped=len(pregame) - len(read))
    gap = timedelta(seconds=rules.CLOSING_MAX_GAP_SECONDS)
    for earlier, later in itertools.pairwise(read):
        if later.captured_at - earlier.captured_at > gap:
            tallies.capture_gaps += 1
    closing_row = read[-1] if read else None
    closing_valid = (
        closing_row is not None
        and live is not None
        and live.captured_at - closing_row.captured_at <= gap
    )
    wrapped = cast(SportsDataProvider, OneBookOrder(provider))
    seen: set[tuple[str, float | None, str, str]] = set()
    # At most MAX_RECORDS_PER_GAME first flags are held, each with its capture's quotes;
    # later distinct flags are only counted (their keys are kept to tell them apart).
    first_flags: list[_FirstFlag] = []
    over_cap = 0
    closing: tuple[dict[str, tuple[list[list[Any]], dict[tuple[str, str], str]]], dict[str, Any]]
    closing = ({}, {})
    try:
        for row in read:
            markets, clock = _read_capture(session, wrapped, settings, event_id, row.captured_at)
            for market in rules.MARKETS:
                if market not in markets:
                    continue
                quotes, names = markets[market]
                checks, abstentions = quant_market.value_check_counts(quotes, clock, market)
                tallies.outcome_checks += checks
                tallies.outcome_abstentions += abstentions
                found = quant_market.value_candidates(quotes, clock, market)
                for line, keys, outcome in sorted(found, key=_order):
                    key = (market, line, keys, outcome)
                    if key in seen:
                        continue
                    seen.add(key)
                    if len(first_flags) < rules.MAX_RECORDS_PER_GAME:
                        first_flags.append(_FirstFlag(key, row.captured_at, quotes, clock, names))
                    else:
                        over_cap += 1
            if row is closing_row:
                closing = (markets, clock)
    except _Refused as refused:
        return append_scored_game(
            session, series, replace(base, status="error", error=refused.code), []
        )
    except _Busy:
        return None
    kept = first_flags
    recorder = Recorder(now)
    scored: list[ScoredFlag] = []
    flag_errors = 0
    final_json = None if final is None else {"home": final.home, "away": final.away}
    for flag in kept:
        market, line, keys, outcome = flag.key
        closing_json = None
        if closing_valid and closing_row is not None:
            closing_quotes = closing[0].get(market, ([], {}))[0]
            closing_json = {
                "captured_at": codecs.iso(closing_row.captured_at),
                "quotes": closing_quotes,
                "clock": closing[1],
            }
        inputs = {
            "market": market,
            "keys": keys,
            "outcome": outcome,
            "group_line": line,
            "flagged": {
                "captured_at": codecs.iso(flag.captured_at),
                "quotes": flag.quotes,
                "clock": flag.clock,
            },
            "closing": closing_json,
            "final": final_json,
        }
        try:
            outputs, record = recorder.run("scorecard.value_flag", "flag", inputs)
        except (QuantError, ValueError, KeyError) as exc:
            logger.warning(
                "scorecard_flag_refused",
                extra={"event_id": event_id, "error": type(exc).__name__},
            )
            flag_errors += 1
            continue
        assert record is not None
        name = flag.names.get((outputs["book_key"], outcome), outcome)
        scored.append(ScoredFlag(market, name, flag.captured_at, outputs, record))
    game = replace(
        base,
        closing_captured_at=closing_row.captured_at if closing_valid and closing_row else None,
        captures_read=tallies.captures_read,
        captures_skipped=tallies.captures_skipped,
        capture_gaps=tallies.capture_gaps,
        outcome_checks=tallies.outcome_checks,
        outcome_abstentions=tallies.outcome_abstentions,
        over_cap=over_cap,
        flag_errors=flag_errors,
        final_home=None if final is None else final.home,
        final_away=None if final is None else final.away,
    )
    return append_scored_game(session, series, game, scored)


# ------------------------------------------------------------------ the queue
def _span_row(span: EventSpan, status: str, now: datetime) -> GameRow:
    return GameRow(
        event_id=span.event_id,
        league=span.league,
        home_team_id=span.home_team_id,
        away_team_id=span.away_team_id,
        start_time=span.last_start_time,
        status=status,
        first_captured_at=span.first_captured_at,
        scored_at=now,
    )


def _scored_event_ids(session: Session, series_id: int, event_ids: Sequence[str]) -> set[str]:
    found: set[str] = set()
    for start in range(0, len(event_ids), 500):
        chunk = list(event_ids[start : start + 500])
        found.update(
            session.scalars(
                select(ScorecardGame.event_id).where(
                    ScorecardGame.series_id == series_id, ScorecardGame.event_id.in_(chunk)
                )
            )
        )
    return found


def _rotated[T](items: list[T], now: datetime) -> list[T]:
    """``items`` from a start that moves on by ``MAX_FINAL_LOOKUPS_PER_PASS`` every worker
    turn, so consecutive turns look up consecutive windows and a group of n games is
    covered within ceil(n / 5) turns, whatever sits at its head."""
    if not items:
        return items
    turn = math.floor(now.timestamp() / rules.ROTATION_SECONDS)
    start = (turn * rules.MAX_FINAL_LOOKUPS_PER_PASS) % len(items)
    return items[start:] + items[:start]


def _lookup(provider: SportsDataProvider, event_id: str) -> tuple[bool, Event | None]:
    """(answered, event): a provider error means not ready this pass."""
    try:
        return True, provider.get_event(event_id)
    except Exception as exc:  # any provider failure: try again later
        logger.warning(
            "scorecard_lookup_failed", extra={"event_id": event_id, "error": type(exc).__name__}
        )
        return False, None


@dataclass
class _Queue:
    stuck_due: list[EventSpan] = field(default_factory=list)
    stuck_waiting: list[EventSpan] = field(default_factory=list)
    deadline: list[EventSpan] = field(default_factory=list)
    rest: list[EventSpan] = field(default_factory=list)


def _queue(session: Session, provider_name: str, series: ScorecardSeries, now: datetime) -> _Queue:
    since = now - timedelta(hours=rules.CANDIDATE_WINDOW_HOURS)
    spans = [
        s
        for s in recent_event_spans(session, provider_name, since)
        if s.first_captured_at >= series.started_at
    ]
    done = _scored_event_ids(session, series.id, [s.event_id for s in spans])
    latest = latest_odds_capture(session, provider_name, now)
    deadline = timedelta(hours=rules.FINAL_WAIT_HOURS)
    grace = timedelta(hours=archive_capture.UPCOMING_GRACE_HOURS)
    queue = _Queue()
    live: list[EventSpan] = []
    others: list[EventSpan] = []
    for span in spans:
        if span.event_id in done or (latest is not None and span.last_captured_at >= latest):
            continue
        past_deadline = now - span.last_captured_at >= deadline
        if span.last_status == "upcoming" and now >= span.last_start_time + grace:
            (queue.stuck_due if past_deadline else queue.stuck_waiting).append(span)
        elif past_deadline:
            queue.deadline.append(span)
        elif span.last_status == "live":
            live.append(span)
        else:
            others.append(span)
    queue.deadline.sort(key=lambda s: (s.last_captured_at, s.event_id))
    queue.rest = _rotated(live, now) + _rotated(others, now)
    return queue


def build(
    session: Session,
    provider: SportsDataProvider,
    settings: Settings,
    signal: Signal | None = None,
) -> PassResult:
    """Steps 3 to 6 of a pass, after the gates (module docstring). The signal is read
    from ``signals.SIGNALS`` at call time."""
    signal = signal or rules.SIGNALS["value_flags"]
    now = provider.now()
    series = current_series(session, signal, provider.name, now)
    if series is None:
        return PassResult(
            exit_code=1,
            message=(
                f"Open scorecards: the signal {signal.key} already has {rules.MAX_SERIES} "
                "series; a new one needs a decision; nothing built."
            ),
        )
    result = PassResult(series_id=series.id)
    records, games = series_counts(session, series.id)
    if is_full(records, games):
        result.message = (
            f"Open scorecards: series {series.id} is full ({records} records, {games} games); "
            "nothing built."
        )
        return result
    room = rules.MAX_SERIES_GAMES - games
    queue = _queue(session, provider.name, series, now)
    session.rollback()  # end the read transaction before any write
    waiting = len(queue.stuck_waiting) + len(queue.deadline) + len(queue.rest)
    # a. stuck upcoming past the deadline: no lookup, no quotes read
    written = queue.stuck_due[: min(rules.MAX_NO_LIVE_WRITES_PER_PASS, room)]
    for span in written:
        append_scored_game(session, series, _span_row(span, "no_live_capture", now), [])
        session.commit()
        room -= 1
    result.no_live_capture = len(written)
    waiting += len(queue.stuck_due) - len(written)
    # b, then c: at most MAX_FINAL_LOOKUPS_PER_PASS lookups, stop at the first ready game
    ready: tuple[EventSpan, Score | None] | None = None
    for span in queue.deadline:
        if result.lookups >= rules.MAX_FINAL_LOOKUPS_PER_PASS or room <= 0:
            break
        result.lookups += 1
        answered, event = _lookup(provider, span.event_id)
        if not answered:
            continue
        waiting -= 1
        if event is not None and event.status == "upcoming":
            append_scored_game(session, series, _span_row(span, "listed_upcoming", now), [])
            session.commit()
            room -= 1
            result.listed_upcoming += 1
            continue
        final = event.score if event is not None and event.status == "final" else None
        ready = (span, final)
        break
    if ready is None:
        for span in queue.rest:
            if result.lookups >= rules.MAX_FINAL_LOOKUPS_PER_PASS or room <= 0:
                break
            result.lookups += 1
            answered, event = _lookup(provider, span.event_id)
            if (
                answered
                and event is not None
                and event.status == "final"
                and event.score is not None
            ):
                waiting -= 1
                ready = (span, event.score)
                break
    if ready is not None:
        span, final = ready
        game = score_game(session, provider, settings, series, span.event_id, now, final)
        if game is None:
            session.rollback()
            waiting += 1
        else:
            session.commit()
            if game.status == "scored":
                result.scored += 1
                result.records += game.record_count
            elif game.status == "archive_pruned":
                result.archive_pruned += 1
            else:
                result.errors += 1
    result.waiting = waiting
    return result


def run_pass(
    engine: Engine,
    settings: Settings,
    make_provider: Callable[[], SportsDataProvider],
    provider_name: str,
    signal: Signal | None = None,
) -> PassResult:
    """One pass: the gates, then (and only then) the provider, then :func:`build`.
    Raises :class:`SeriesVersionMismatch`, ``AssertionError`` or a database error, with
    nothing of the failing game written; the script exits 1 on each."""
    with Session(engine) as session:
        gates = check_gates(session, settings, provider_name)
        if gates.stop is not None:
            return gates.stop
        session.rollback()
        provider = make_provider()
        try:
            result = build(session, provider, settings, signal)
            result.capture_interval = gates.capture_interval
            return result
        except (SQLAlchemyError, AssertionError, SeriesVersionMismatch):
            session.rollback()
            raise


__all__ = [
    "ARCHIVE_OFF_MESSAGE",
    "GAME_STATUSES",
    "OFF_MESSAGE",
    "SCORECARD_WRITE_LOCK",
    "GameRow",
    "Gates",
    "OneBookOrder",
    "PassResult",
    "ScoredFlag",
    "SeriesVersionMismatch",
    "append_scored_game",
    "backed_off_since",
    "backoff_limit_seconds",
    "build",
    "check_gates",
    "current_series",
    "is_full",
    "run_pass",
    "score_game",
    "series_counts",
    "versions_of",
    "write_lock",
]
