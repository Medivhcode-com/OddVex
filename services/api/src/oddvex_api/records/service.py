"""The tax-year report of the records pack (F05): a builder with no arithmetic.

It reads the year's settled bets and statements as text, hands them to
``records.tax_year`` (and, while ``tax_estimate`` is on, ``records.loss_estimate``)
through the provenance carrier, and fills the response from the methods' outputs alone.
The export renders the same object; nothing else computes a figure.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Bet, RecordsStatement, RecordsStatementRow
from ..errors import ApiError
from ..provenance import codecs
from ..provenance.bindings import number_spec, subject_spec
from ..provenance.collector import NO_PROVENANCE, Provenance
from ..ratelimit import InProgressCounter, SlidingWindowRateLimiter, too_many_requests
from ..textnorm import fold
from . import limits, tax_rules
from .schemas import (
    MissingPeriodOut,
    RecordDayOut,
    RecordsLimitsOut,
    RecordsOverviewOut,
    RecordsTotalsOut,
    RecordsUsageOut,
    ReportStatementOut,
    SportsbookRecordOut,
    TaxEstimateOut,
    TaxYearReportOut,
)
from .statements import statement_outs, stored_rows

TIME_ZONES = (
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
    "UTC",
)

NOTE = (
    "Winnings and losses come from your settled bets, counted bet by bet in {zone} days. "
    "These are records, not a tax return."
)

_TOTALS = (
    "wagers",
    "winnings",
    "losses",
    "net",
    "dated_by_placement",
    "wagers_without_amount",
)
_BOOK_FIELDS = tuple(SportsbookRecordOut.model_fields)
_DAY_FIELDS = tuple(RecordDayOut.model_fields)
_MISSING_FIELDS = tuple(MissingPeriodOut.model_fields)
_ESTIMATE_BOUND = (
    "wagers",
    "wagers_without_amount",
    "winnings",
    "losses",
    "loss_fraction",
    "loss_cap",
    "deductible_estimate",
)


def current_year(now: datetime, time_zone: str) -> int:
    return now.astimezone(ZoneInfo(time_zone)).year


def check_tax_year(tax_year: int, now: datetime, time_zone: str) -> None:
    latest = current_year(now, time_zone)
    if not limits.EARLIEST_TAX_YEAR <= tax_year <= latest:
        raise ApiError(
            422,
            "tax_year_out_of_range",
            f"Choose a tax year from {limits.EARLIEST_TAX_YEAR} to {latest}.",
            details={"earliest": limits.EARLIEST_TAX_YEAR, "latest": latest},
        )


# -------------------------------------------------------------------- inputs
@dataclass(frozen=True, slots=True)
class WagerRow:
    """A settled bet as read for the report and the wager CSV."""

    id: str
    sportsbook: str
    key: str
    bet_type: str
    result: str | None
    stake: str | None
    payout: str | None
    profit: str | None
    when: str
    dated_by: str


def load_wagers(db: Session, user_id: str, tax_year: int) -> list[WagerRow]:
    """Settled bets whose settlement time (placement when there is none) lies from 31
    December before the year to the end of 1 January after it, in UTC. Every offered zone
    is between UTC-10 and UTC, so a local date is the UTC date or the day before: only the
    later end needs the extra day, and the earlier one is a margin that changes nothing
    (the method keeps only the bets whose local date is in the year)."""
    when = func.coalesce(Bet.settled_at, Bet.placed_at)
    start = datetime(tax_year - 1, 12, 31, tzinfo=UTC)
    end = datetime(tax_year + 1, 1, 2, tzinfo=UTC)
    rows = db.execute(
        select(
            Bet.id,
            Bet.sportsbook,
            Bet.sportsbook_key,
            Bet.bet_type,
            Bet.result,
            Bet.stake,
            Bet.payout,
            Bet.profit,
            Bet.settled_at,
            Bet.placed_at,
        )
        .where(Bet.user_id == user_id, Bet.status == "settled", when >= start, when < end)
        .order_by(when, Bet.id)
    )
    return [
        WagerRow(
            id=row.id,
            sportsbook=row.sportsbook,
            key=row.sportsbook_key if row.sportsbook_key is not None else fold(row.sportsbook),
            bet_type=row.bet_type,
            result=row.result,
            stake=codecs.number(row.stake),
            payout=codecs.number(row.payout),
            profit=codecs.number(row.profit),
            when=codecs.iso(row.settled_at or row.placed_at) or "",
            dated_by="settled" if row.settled_at is not None else "placed",
        )
        for row in rows
    ]


def wager_lines(wagers: list[WagerRow]) -> list[list[Any]]:
    """The ``wagers`` input of both methods."""
    return [[w.key, w.sportsbook, w.profit, w.when, w.dated_by] for w in wagers]


def load_statements(
    db: Session, user_id: str, tax_year: int
) -> tuple[list[RecordsStatement], list[list[Any]]]:
    """The statements whose period meets the year, and the ``statements`` input: each
    with its rows dated in the year, in date order."""
    first, last = date(tax_year, 1, 1), date(tax_year, 12, 31)
    statements = list(
        db.scalars(
            select(RecordsStatement)
            .where(
                RecordsStatement.user_id == user_id,
                RecordsStatement.period_start <= last,
                RecordsStatement.period_end >= first,
            )
            .order_by(RecordsStatement.period_start, RecordsStatement.id)
        )
    )
    rows: dict[str, list[list[Any]]] = {st.id: [] for st in statements}
    if statements:
        for row in db.execute(
            select(
                RecordsStatementRow.statement_id,
                RecordsStatementRow.book,
                RecordsStatementRow.settled_on,
                RecordsStatementRow.profit,
                RecordsStatementRow.stake,
                RecordsStatementRow.payout,
            )
            .where(
                RecordsStatementRow.statement_id.in_(list(rows)),
                RecordsStatementRow.settled_on >= first,
                RecordsStatementRow.settled_on <= last,
            )
            .order_by(
                RecordsStatementRow.statement_id,
                RecordsStatementRow.settled_on,
                RecordsStatementRow.id,
            )
        ):
            rows[row.statement_id].append(
                [
                    row.book,
                    row.settled_on.isoformat(),
                    codecs.number(row.profit),
                    codecs.number(row.stake),
                    codecs.number(row.payout),
                ]
            )
    lines = [
        [
            st.id,
            st.period_start.isoformat(),
            st.period_end.isoformat(),
            [list(book) for book in st.books],
            rows[st.id],
        ]
        for st in statements
    ]
    return statements, lines


# -------------------------------------------------------------------- report
@dataclass
class Built:
    report: TaxYearReportOut
    wagers: list[WagerRow]
    #: Indexes into ``wagers`` of the bets counted, and their local dates.
    counted: list[tuple[int, str]]


def too_many_sportsbooks(found: int) -> ApiError:
    return ApiError(
        422,
        "too_many_sportsbooks",
        f"This year has bets or statements at more than {limits.MAX_REPORT_SPORTSBOOKS} "
        "sportsbooks, more than one report can hold.",
        details={"limit": limits.MAX_REPORT_SPORTSBOOKS, "found": found},
    )


def build_report(
    db: Session,
    user_id: str,
    tax_year: int,
    time_zone: str,
    now: datetime,
    *,
    estimate_on: bool,
    prov: Provenance = NO_PROVENANCE,
) -> Built:
    wagers = load_wagers(db, user_id, tax_year)
    statements, statement_lines = load_statements(db, user_id, tax_year)
    keys = {w.key for w in wagers} | {key for st in statements for _, key in st.books}
    if len(keys) > limits.MAX_REPORT_SPORTSBOOKS:
        raise too_many_sportsbooks(len(keys))
    lines = wager_lines(wagers)
    period = {"tax_year": tax_year, "time_zone": time_zone}
    clock = prov.now if prov.enabled and prov.now is not None else now

    estimate: TaxEstimateOut | None = None
    if estimate_on:
        ec = prov.carrier()
        eo = ec.calc(
            "records.loss_estimate",
            wagers=lines,
            period=period,
            rules=tax_rules.RULES,
            bind={name: name for name in (*_ESTIMATE_BOUND, "status")},
        )
        estimated = eo["status"] == "estimated"
        estimate = ec.seal(
            TaxEstimateOut(
                status=eo["status"],
                label=tax_rules.LABEL,
                explanation=tax_rules.EXPLANATION if estimated else tax_rules.NO_RULE_EXPLANATION,
                as_of=clock,
                limited_by=eo["limited_by"],
                checked_on=date.fromisoformat(eo["checked_on"]) if eo["checked_on"] else None,
                citation=eo["citation"],
                **{name: eo[name] for name in _ESTIMATE_BOUND},
            )
        )

    c = prov.carrier()
    out = c.calc(
        "records.tax_year",
        wagers=lines,
        statements=statement_lines,
        period=period,
        clock={"now": codecs.iso(clock)},
        bind=_report_bindings(),
    )

    def rows_of(prefix: str, fields: tuple[str, ...]) -> list[dict[str, Any]]:
        columns = [out[f"{prefix}[*].{name}"] for name in fields]
        return [dict(zip(fields, values, strict=True)) for values in zip(*columns, strict=True)]

    report = TaxYearReportOut(
        tax_year=out["tax_year"],
        time_zone=out["time_zone"],
        as_of=clock,
        through=date.fromisoformat(out["through"]),
        totals=RecordsTotalsOut(**{name: out[f"totals.{name}"] for name in _TOTALS}),
        by_sportsbook=[
            SportsbookRecordOut(**row) for row in rows_of("by_sportsbook", _BOOK_FIELDS)
        ],
        days=[RecordDayOut(**row) for row in rows_of("days", _DAY_FIELDS)],
        missing_periods=[
            MissingPeriodOut(**row) for row in rows_of("missing_periods", _MISSING_FIELDS)
        ],
        statements=[
            ReportStatementOut(
                statement_id=st.id,
                label=st.label,
                kind=st.kind,  # type: ignore[arg-type]
                period_start=st.period_start,
                period_end=st.period_end,
            )
            for st in statements
        ],
        estimate=estimate,
        note=NOTE.format(zone=time_zone),
    )
    counted = list(zip(out["counted[*].line"], out["counted[*].date"], strict=True))
    return Built(c.seal(report), wagers, counted)


def _report_bindings() -> dict[str, str]:
    paths = ["tax_year", "time_zone", *(f"totals.{name}" for name in _TOTALS)]
    for prefix, model in (
        ("by_sportsbook", SportsbookRecordOut),
        ("days", RecordDayOut),
        ("missing_periods", MissingPeriodOut),
    ):
        subjects = set(subject_spec(model) or [])
        for name, info in model.model_fields.items():
            if number_spec(info) is not None or name in subjects:
                paths.append(f"{prefix}[*].{name}")
    return {path: path for path in paths}


# ------------------------------------------------------------------ overview
def overview(
    db: Session, user_id: str, time_zone: str, now: datetime, body_bytes: int
) -> RecordsOverviewOut:
    zone = ZoneInfo(time_zone)
    latest = now.astimezone(zone).year
    statements = list(
        db.scalars(
            select(RecordsStatement)
            .where(RecordsStatement.user_id == user_id)
            .order_by(RecordsStatement.period_start, RecordsStatement.id)
        )
    )
    earliest_bet = db.scalar(
        select(func.min(func.coalesce(Bet.settled_at, Bet.placed_at))).where(
            Bet.user_id == user_id, Bet.status == "settled"
        )
    )
    starts = [st.period_start.year for st in statements]
    if earliest_bet is not None:
        moment = earliest_bet if earliest_bet.tzinfo else earliest_bet.replace(tzinfo=UTC)
        starts.append(moment.astimezone(zone).year)
    first = max(limits.EARLIEST_TAX_YEAR, min([*starts, latest]))
    names = sorted(
        set(db.scalars(select(Bet.sportsbook).where(Bet.user_id == user_id).distinct().limit(500))),
        key=lambda name: (name.casefold(), name),
    )
    return RecordsOverviewOut(
        time_zone=time_zone,  # type: ignore[arg-type]
        current_tax_year=latest,
        tax_years=list(range(latest, first - 1, -1)),
        time_zones=list(TIME_ZONES),  # type: ignore[arg-type]
        tracker_sportsbooks=names,
        statements=statement_outs(db, user_id, statements),
        limits=RecordsLimitsOut(
            statements=limits.MAX_STATEMENTS,
            rows=limits.MAX_ROWS,
            rows_per_statement=limits.MAX_ROWS_PER_STATEMENT,
            csv_characters=limits.MAX_CSV_CHARACTERS,
            body_bytes=body_bytes,
            sportsbooks_per_statement=limits.MAX_BOOKS_PER_STATEMENT,
            sportsbooks_per_account=limits.MAX_BOOKS_PER_ACCOUNT,
        ),
        used=RecordsUsageOut(statements=len(statements), rows=stored_rows(db, user_id)),
    )


# ----------------------------------------------------------------- build slot
def records_busy() -> ApiError:
    return ApiError(
        429,
        "records_busy",
        "Too many records reports are being built. Try again in a moment.",
        details={"retry_after_seconds": 1},
        headers={"Retry-After": "1"},
    )


def check_report_rate(request: Request, user_id: str) -> None:
    """At most :data:`limits.REPORTS_PER_MINUTE` reports a minute per user (429
    ``rate_limited`` with ``Retry-After``) while ``rate_limit_enabled`` is on. Called from
    an async dependency, so on the event loop: the limiter is created once."""
    state = request.app.state
    if not state.settings.rate_limit_enabled:
        return
    limiter = getattr(state, "records_report_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(60.0)
        state.records_report_limiter = limiter
    allowed, retry_after = limiter.check(user_id, limits.REPORTS_PER_MINUTE)
    if not allowed:
        raise too_many_requests(retry_after)


def _counter(request: Request) -> InProgressCounter:
    state = request.app.state
    counter = getattr(state, "records_builds", None)
    if counter is None:
        counter = InProgressCounter()
        state.records_builds = counter
    return counter


async def take_build_slot(request: Request, user_id: str) -> AsyncIterator[None]:
    """One of :data:`limits.BUILDS_AT_ONCE` process-wide slots and the user's one slot,
    held until the answer is serialised; 429 ``records_busy`` when either is taken."""
    counter = _counter(request)
    if not counter.enter("all", limits.BUILDS_AT_ONCE):
        raise records_busy()
    if not counter.enter(f"user:{user_id}", limits.BUILDS_PER_USER):
        counter.leave("all")
        raise records_busy()
    try:
        yield
    finally:
        counter.leave(f"user:{user_id}")
        counter.leave("all")
