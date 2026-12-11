"""The reads behind the open scorecard routes (F12).

**One consistent read.** Each answer first reads one bound per series it serves, ``G``,
the largest ``scorecard_games.id`` of the series (null for an empty series), and every
later statement is filtered ``game_id <= G`` (records) or ``id <= G`` (games). The
builder's inserts are serialized and a game commits together with its records
(``builder.write_lock``), so the rows under ``G`` are fixed: a game committed after ``G``
was read is in no part of this answer, whenever the statements run.

**Numbers.** Every figure and every count beside it comes from one
``scorecard.series_summary`` call over the series' facts; a record's numbers are the
stored outputs of ``scorecard.value_flag``, and on the default path no method runs for
them. ``as_of`` is the ``scored_at`` of game ``G``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from ..db import ScorecardGame, ScorecardRecord, ScorecardSeries
from ..provenance import registry
from ..provenance.collector import NO_PROVENANCE, Provenance
from ..providers import SportsDataProvider
from ..schemas import PriceOut, SportsbookRef, TeamRef
from . import builder
from . import signals as rules
from .schemas import (
    ScorecardAbstentionsOut,
    ScorecardBinOut,
    ScorecardEventOut,
    ScorecardFigureOut,
    ScorecardIndexOut,
    ScorecardRecordOut,
    ScorecardRecordPageOut,
    ScorecardResultsOut,
    ScorecardSeriesBriefOut,
    ScorecardSeriesOut,
    ScorecardSignalOut,
    ScorecardSummaryOut,
    ScorecardWithoutCloseOut,
)
from .signals import Signal

#: The summary's arguments: figures need 30 records in 30 games; 95% intervals.
MIN_SAMPLE = 30
MIN_GAMES = 30
Z = 1.96

_FIGURES = {"mean_clv": "clv", "beat_close_rate": "beat", "mean_edge_at_flag": "edge"}
_FIGURE_PARTS = ("sample_size", "games", "value", "ci_low", "ci_high")
_BIN_PARTS = {
    "low": "bin_low",
    "high": "bin_high",
    "sample_size": "bin_n",
    "games": "bin_games",
    "mean_predicted": "bin_mean_predicted",
    "won": "bin_won",
    "observed_rate": "bin_rate",
    "ci_low": "bin_ci_low",
    "ci_high": "bin_ci_high",
}
_RESULTS = ("won", "lost", "push", "no_result")
_REASONS = ("no_closing_capture", "line_not_quoted_at_close", "too_few_books_at_close")


def _figure_output(prefix: str, part: str) -> str:
    """The ``scorecard.series_summary`` output shown as ``part`` of a figure."""
    if part == "value":
        return {"clv": "clv_mean", "edge": "edge_mean", "beat": "beat_rate"}[prefix]
    return f"{prefix}_{'n' if part == 'sample_size' else part}"


#: Where each summary output is shown (paths relative to ``ScorecardSummaryOut``).
SUMMARY_BIND: dict[str, str] = {
    "records": "records",
    "games": "games",
    "min_sample": "min_sample",
    "min_games": "min_games",
    "confidence_level": "confidence_level",
    "beat_close_count": "beat_count",
    **{f"results.{k}": k for k in _RESULTS},
    **{f"records_without_close.{k}": k for k in _REASONS},
    **{
        f"{name}.{part}": _figure_output(prefix, part)
        for name, prefix in _FIGURES.items()
        for part in _FIGURE_PARTS
    },
    **{f"calibration[*].{part}": output for part, output in _BIN_PARTS.items()},
}

#: Where each stored output of ``scorecard.value_flag`` is shown on a record.
RECORD_BIND: dict[str, str] = {
    "line": "line",
    "price": "best_price",
    "consensus_probability": "consensus_probability",
    "books_in_consensus": "books_in_consensus",
    "edge": "edge",
    "closing_probability": "closing_probability",
    "closing_books": "closing_books",
    "clv": "clv",
}


# ------------------------------------------------------------------ series
def series_of(session: Session, signal: Signal, provider_name: str) -> list[ScorecardSeries]:
    return list(
        session.scalars(
            select(ScorecardSeries)
            .where(ScorecardSeries.signal == signal.key, ScorecardSeries.provider == provider_name)
            .order_by(ScorecardSeries.id)
        )
    )


def find(
    session: Session, signal: Signal, provider_name: str, series_id: int
) -> ScorecardSeries | None:
    series = session.get(ScorecardSeries, series_id)
    if series is None or series.signal != signal.key or series.provider != provider_name:
        return None
    return series


def is_current(series: ScorecardSeries, signal: Signal) -> bool:
    try:
        s, c = builder.versions_of(signal)
    except builder.SeriesVersionMismatch:
        return False
    return (
        series.signal_version == s
        and series.scoring_version == c
        and series.rules_version == signal.rules_version
    )


def bound_of(session: Session, series_id: int) -> int | None:
    """``G``: the newest game of the series, read once per answer (module docstring)."""
    value = session.scalar(
        select(func.max(ScorecardGame.id)).where(ScorecardGame.series_id == series_id)
    )
    return None if value is None else int(value)


def as_of_of(session: Session, bound: int | None) -> datetime | None:
    if bound is None:
        return None
    return session.scalar(select(ScorecardGame.scored_at).where(ScorecardGame.id == bound))


@dataclass(frozen=True)
class GameCounts:
    """One aggregate over the game rows of a series up to the bound."""

    considered: int = 0
    by_status: Mapping[str, int] | None = None
    without_closing: int = 0
    without_final: int = 0
    with_gaps: int = 0
    captures_read: int = 0
    captures_skipped: int = 0
    outcome_checks: int = 0
    outcome_abstentions: int = 0
    over_cap: int = 0
    flag_errors: int = 0
    records: int = 0
    games_with_records: int = 0


def game_counts(session: Session, series_id: int, bound: int | None) -> GameCounts:
    if bound is None:
        return GameCounts(by_status=dict.fromkeys(builder.GAME_STATUSES, 0))
    g = ScorecardGame
    scored = g.status == "scored"

    def count_if(*conditions: Any) -> Any:
        return func.coalesce(func.sum(case((and_(*conditions), 1), else_=0)), 0)

    statuses = [count_if(g.status == status) for status in builder.GAME_STATUSES]
    row = session.execute(
        select(
            func.count(),
            *statuses,
            count_if(scored, g.closing_captured_at.is_(None)),
            count_if(scored, g.final_home.is_(None)),
            count_if(scored, g.capture_gaps > 0),
            func.coalesce(func.sum(g.captures_read), 0),
            func.coalesce(func.sum(g.captures_skipped), 0),
            func.coalesce(func.sum(g.outcome_checks), 0),
            func.coalesce(func.sum(g.outcome_abstentions), 0),
            func.coalesce(func.sum(g.over_cap), 0),
            func.coalesce(func.sum(g.flag_errors), 0),
            func.coalesce(func.sum(g.record_count), 0),
            count_if(g.record_count > 0),
        ).where(g.series_id == series_id, g.id <= bound)
    ).one()
    values = [int(v) for v in row]
    n = len(builder.GAME_STATUSES)
    return GameCounts(
        considered=values[0],
        by_status=dict(zip(builder.GAME_STATUSES, values[1 : 1 + n], strict=True)),
        without_closing=values[1 + n],
        without_final=values[2 + n],
        with_gaps=values[3 + n],
        captures_read=values[4 + n],
        captures_skipped=values[5 + n],
        outcome_checks=values[6 + n],
        outcome_abstentions=values[7 + n],
        over_cap=values[8 + n],
        flag_errors=values[9 + n],
        records=values[10 + n],
        games_with_records=values[11 + n],
    )


def facts(session: Session, series_id: int, bound: int | None) -> list[list[Any]]:
    """``[record_id, game_id, consensus_probability, edge, clv, result, closing_reason]``
    per record up to the bound, in id order: the ``facts`` of ``scorecard.series_summary``
    (at most ``MAX_SERIES_RECORDS`` lines)."""
    if bound is None:
        return []
    r = ScorecardRecord
    rows = session.execute(
        select(r.id, r.game_id, r.consensus_probability, r.edge, r.clv, r.result, r.closing_reason)
        .where(r.series_id == series_id, r.game_id <= bound)
        .order_by(r.id)
    )
    return [
        [int(row[0]), int(row[1]), float(row[2]), float(row[3]), row[4], row[5], row[6]]
        for row in rows
    ]


def brief(
    session: Session,
    series: ScorecardSeries,
    signal: Signal,
    bound: int | None,
    counts: GameCounts,
    records: int | None = None,
    games_with_records: int | None = None,
) -> ScorecardSeriesBriefOut:
    """The series' brief. ``records`` and ``games_with_records`` are the summary's outputs
    when the caller has them (the series route), else the aggregate's."""
    total_records = counts.records if records is None else records
    total_games = counts.considered
    return ScorecardSeriesBriefOut(
        id=series.id,
        signal_method=series.signal_method,
        signal_version=series.signal_version,
        scoring_method=series.scoring_method,
        scoring_version=series.scoring_version,
        rules_version=series.rules_version,
        started_at=series.started_at,
        current=is_current(series, signal),
        as_of=as_of_of(session, bound),
        records=total_records,
        games_with_records=(
            counts.games_with_records if games_with_records is None else games_with_records
        ),
        games_considered=total_games,
        full=builder.is_full(total_records, total_games),
    )


def index(session: Session, provider: SportsDataProvider) -> ScorecardIndexOut:
    signals_out = []
    times: list[datetime] = []
    for signal in rules.SIGNALS.values():
        briefs = []
        for series in series_of(session, signal, provider.name):
            bound = bound_of(session, series.id)
            out = brief(session, series, signal, bound, game_counts(session, series.id, bound))
            if out.as_of is not None:
                times.append(out.as_of)
            briefs.append(out)
        signals_out.append(
            ScorecardSignalOut(
                key=signal.key,  # type: ignore[arg-type]
                name=signal.name,
                description=signal.description,
                series=briefs,
            )
        )
    return ScorecardIndexOut(
        data_mode=provider.data_mode,  # type: ignore[arg-type]
        as_of=max(times) if times else None,
        signals=signals_out,
    )


# ------------------------------------------------------------------ summary
def summarize(facts_: Sequence[Sequence[Any]], prov: Provenance) -> ScorecardSummaryOut:
    """``scorecard.series_summary`` over the facts, with one implementation on both paths."""
    c = prov.carrier()
    out = c.calc(
        "scorecard.series_summary",
        facts=[list(f) for f in facts_],
        min_sample=MIN_SAMPLE,
        min_games=MIN_GAMES,
        z=Z,
        bind=SUMMARY_BIND,
    )

    def figure(prefix: str) -> ScorecardFigureOut:
        return ScorecardFigureOut(
            **{part: out[_figure_output(prefix, part)] for part in _FIGURE_PARTS}
        )

    bins = [
        ScorecardBinOut(**{part: out[output][i] for part, output in _BIN_PARTS.items()})
        for i in range(len(out["bin_low"]))
    ]
    return c.seal(
        ScorecardSummaryOut(
            records=out["records"],
            games=out["games"],
            min_sample=out["min_sample"],
            min_games=out["min_games"],
            confidence_level=out["confidence_level"],
            mean_clv=figure("clv"),
            beat_close_rate=figure("beat"),
            beat_close_count=out["beat_count"],
            results=ScorecardResultsOut(**{k: out[k] for k in _RESULTS}),
            records_without_close=ScorecardWithoutCloseOut(**{k: out[k] for k in _REASONS}),
            calibration=bins,
            mean_edge_at_flag=figure("edge"),
        )
    )


def abstentions(counts: GameCounts) -> ScorecardAbstentionsOut:
    by_status = counts.by_status or {}
    return ScorecardAbstentionsOut(
        games_scored=by_status.get("scored", 0),
        games_archive_pruned=by_status.get("archive_pruned", 0),
        games_error=by_status.get("error", 0),
        games_no_live_capture=by_status.get("no_live_capture", 0),
        games_listed_upcoming=by_status.get("listed_upcoming", 0),
        games_without_closing=counts.without_closing,
        games_without_final=counts.without_final,
        games_with_capture_gaps=counts.with_gaps,
        captures_read=counts.captures_read,
        captures_skipped=counts.captures_skipped,
        outcome_checks=counts.outcome_checks,
        outcome_abstentions=counts.outcome_abstentions,
        flags_over_cap=counts.over_cap,
        flag_errors=counts.flag_errors,
    )


def series_detail(
    session: Session,
    provider: SportsDataProvider,
    signal: Signal,
    series: ScorecardSeries,
    prov: Provenance = NO_PROVENANCE,
    suppressed: bool = False,
) -> ScorecardSeriesOut:
    bound = bound_of(session, series.id)
    counts = game_counts(session, series.id, bound)
    summary = None
    records = games_with_records = None
    if not suppressed:
        summary = summarize(facts(session, series.id, bound), prov)
        records, games_with_records = summary.records, summary.games
    out_brief = brief(session, series, signal, bound, counts, records, games_with_records)
    return ScorecardSeriesOut(
        signal=signal.key,  # type: ignore[arg-type]
        series=out_brief,
        data_mode=provider.data_mode,  # type: ignore[arg-type]
        as_of=out_brief.as_of,
        method=signal.method_text,
        scoring=signal.scoring_text,
        limits=list(signal.limits),
        summary=summary,
        abstentions=abstentions(counts),
    )


# ------------------------------------------------------------------ records
def record_holds(row: ScorecardRecord) -> bool:
    """Whether the stored record describes the row: a registered stored method that takes
    one ``flag`` input, and the row's copies equal its outputs."""
    record = row.record
    if not isinstance(record, dict) or not {"method", "version", "inputs", "outputs"} <= set(
        record
    ):
        return False
    try:
        method = registry.get(record["method"], record["version"])
    except registry.UnknownMethod:
        return False
    out = record["outputs"]
    return (
        method.stored
        and method.inputs == ("flag",)
        and isinstance(out, dict)
        and out.get("consensus_probability") == row.consensus_probability
        and out.get("edge") == row.edge
        and out.get("clv") == row.clv
        and out.get("result") == row.result
        and out.get("closing_reason") == row.closing_reason
        and out.get("outcome_key") == row.outcome_key
        and out.get("book_key") == row.sportsbook_id
    )


def _team(provider: SportsDataProvider, team_id: str) -> TeamRef:
    team = provider.get_team(team_id)
    if team is None:
        return TeamRef(id=team_id, name=team_id, abbreviation=team_id)
    return TeamRef(id=team.id, name=team.name, abbreviation=team.abbreviation)


def record_out(
    row: ScorecardRecord,
    game: ScorecardGame,
    provider: SportsDataProvider,
    books: Mapping[str, str],
    prov: Provenance = NO_PROVENANCE,
) -> ScorecardRecordOut:
    """One record, its numbers read from the stored outputs. With provenance the stored
    call is rerun at its recorded version when the record describes the row; otherwise
    every bound path carries ``stored_value_differs`` and no method is claimed."""
    out = row.record["outputs"]
    c = prov.carrier()
    if prov.enabled:
        if record_holds(row):
            c.stored(row.record, "flag", bind=RECORD_BIND)
        else:
            for path in RECORD_BIND:
                c.mark(path, "stored_value_differs")
    return c.seal(
        ScorecardRecordOut(
            id=row.id,
            flagged_at=row.flagged_at,
            scored_at=game.scored_at,
            event=ScorecardEventOut(
                id=game.event_id,
                league=game.league,
                start_time=game.start_time,
                home_team=_team(provider, game.home_team_id),
                away_team=_team(provider, game.away_team_id),
            ),
            market=row.market,
            outcome_key=row.outcome_key,
            outcome_name=row.outcome_name,
            line=out["line"],
            sportsbook=SportsbookRef(
                key=row.sportsbook_id, name=books.get(row.sportsbook_id, row.sportsbook_id)
            ),
            price=PriceOut(**out["best_price"]),
            consensus_probability=out["consensus_probability"],
            books_in_consensus=out["books_in_consensus"],
            edge=out["edge"],
            closing_captured_at=game.closing_captured_at,
            closing_probability=out["closing_probability"],
            closing_books=out["closing_books"],
            clv=out["clv"],
            beat_close=out["beat_close"],
            closing_reason=out["closing_reason"],
            result=out["result"],
        )
    )


def record_page(
    session: Session,
    provider: SportsDataProvider,
    series: ScorecardSeries,
    before: int | None,
    limit: int,
    prov: Provenance = NO_PROVENANCE,
    suppressed: bool = False,
) -> ScorecardRecordPageOut:
    bound = bound_of(session, series.id)
    as_of = as_of_of(session, bound)
    records: list[ScorecardRecordOut] = []
    next_before = None
    if bound is not None and not suppressed:
        r = ScorecardRecord
        statement = (
            select(r, ScorecardGame)
            .join(ScorecardGame, ScorecardGame.id == r.game_id)
            .where(r.series_id == series.id, r.game_id <= bound)
            .order_by(r.id.desc())
            .limit(limit + 1)
        )
        if before is not None:
            statement = statement.where(r.id < before)
        rows = session.execute(statement).all()
        books = {b.id: b.name for b in provider.list_sportsbooks()}
        records = [record_out(row, game, provider, books, prov) for row, game in rows[:limit]]
        if len(rows) > limit:
            next_before = records[-1].id
    return ScorecardRecordPageOut(
        data_mode=provider.data_mode,  # type: ignore[arg-type]
        series_id=series.id,
        as_of=as_of,
        next_before=next_before,
        records=records,
    )


__all__ = [
    "MIN_GAMES",
    "MIN_SAMPLE",
    "RECORD_BIND",
    "SUMMARY_BIND",
    "Z",
    "find",
    "index",
    "record_holds",
    "record_out",
    "record_page",
    "series_detail",
    "summarize",
]
