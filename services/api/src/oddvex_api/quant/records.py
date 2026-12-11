"""Records pack (F05): a tax year of the user's own settled bets, compared with imported
statements, and the 90% loss estimate. Pure functions of plain JSON data.

Every amount is exact ``Decimal`` arithmetic on cents: an input with more than two
decimal places raises (``ValueError``), it is never rounded. Every output amount is a
string with exactly two places, and zero is ``"0.00"`` (never ``"-0.00"``).

Inputs (built by ``records/service.py`` from stored rows, as text):

* ``wagers``: one line per settled bet in a UTC window from 31 December before the tax
  year to 1 January after it (only the later day is needed: every offered zone is between
  UTC-10 and UTC): ``[sportsbook_key, sportsbook, profit, when, dated_by]``. ``profit`` is the
  stored profit as text or null; ``when`` is the settlement time (or the placement time
  when the bet has none) in ISO 8601, UTC; ``dated_by`` is ``"settled"`` or ``"placed"``.
* ``statements``: one line per imported statement whose period meets the year:
  ``[statement_id, period_start, period_end, books, rows]``; ``books`` is
  ``[[name, key], ...]`` and each row is ``[book, settled_on, profit, stake, payout]``,
  ``book`` an index into ``books``; either ``profit``, or ``stake`` and ``payout``.
* ``period``: ``{"tax_year": 2026, "time_zone": "America/New_York"}``.
* ``clock``: ``{"now": "2026-12-03T15:04:05Z"}``.

``zoneinfo`` decides a wager's local date. Its data can come from the system or from the
``tzdata`` package; the curated vectors and the sampler use only the eight offered zones
and dates from 2008 on, where every source agrees (``docs/QUANT_METHODOLOGY.md``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

#: The time zones a report can be asked in.
TIME_ZONES: tuple[str, ...] = (
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
    "UTC",
)

_SPORTSBOOK_FIELDS = (
    "sportsbook",
    "wagers",
    "winnings",
    "losses",
    "net",
    "covered_days",
    "tracker_covered_winnings",
    "tracker_covered_losses",
    "tracker_covered_net",
    "statement_wagers",
    "statement_winnings",
    "statement_losses",
    "statement_net",
    "difference_winnings",
    "difference_losses",
    "difference_net",
    "status",
)
_DAY_FIELDS = (
    "sportsbook",
    "date",
    "wagers",
    "winnings",
    "losses",
    "net",
    "covered",
    "statement_wagers",
    "statement_winnings",
    "statement_losses",
    "statement_net",
    "status",
)
_MISSING_FIELDS = ("sportsbook", "start", "end", "days", "wagers")

TAX_YEAR_OUTPUTS: tuple[str, ...] = (
    "tax_year",
    "time_zone",
    "through",
    "totals.wagers",
    "totals.winnings",
    "totals.losses",
    "totals.net",
    "totals.dated_by_placement",
    "totals.wagers_without_amount",
    *(f"by_sportsbook[*].{name}" for name in _SPORTSBOOK_FIELDS),
    *(f"days[*].{name}" for name in _DAY_FIELDS),
    *(f"missing_periods[*].{name}" for name in _MISSING_FIELDS),
    "counted[*].line",
    "counted[*].date",
)

LOSS_ESTIMATE_OUTPUTS: tuple[str, ...] = (
    "status",
    "wagers",
    "wagers_without_amount",
    "winnings",
    "losses",
    "loss_fraction",
    "loss_cap",
    "deductible_estimate",
    "limited_by",
    "checked_on",
    "citation",
)

# wager line columns
_KEY, _NAME, _PROFIT, _WHEN, _DATED_BY = range(5)


def cents(text: str) -> Decimal:
    """An amount given as text, exactly; more than two decimal places raises."""
    value = Decimal(text)
    if not value.is_finite() or value != value.quantize(CENT):
        raise ValueError(f"not an amount in cents: {text!r}")
    return value


def money_text(value: Decimal) -> str:
    """Two places, and ``"0.00"`` for zero of either sign."""
    q = value.quantize(CENT)
    return "0.00" if q == 0 else format(q, "f")


def local_date(when: str, zone: ZoneInfo) -> date:
    return datetime.fromisoformat(when).astimezone(zone).date()


class _Tally:
    __slots__ = ("count", "losses", "winnings")

    def __init__(self) -> None:
        self.count = 0
        self.winnings = Decimal(0)
        self.losses = Decimal(0)

    def add(self, profit: Decimal) -> None:
        self.count += 1
        if profit > 0:
            self.winnings += profit
        elif profit < 0:
            self.losses -= profit

    @property
    def net(self) -> Decimal:
        return self.winnings - self.losses

    def same_split(self, other: _Tally) -> bool:
        return self.winnings == other.winnings and self.losses == other.losses


def year_wagers(
    wagers: Sequence[Sequence[Any]], period: Mapping[str, Any]
) -> tuple[list[tuple[int, date, Decimal]], int]:
    """The wagers whose local date falls in the tax year, as ``(line index, local date,
    profit)``, and how many of them have no amount (left out of every figure)."""
    zone = ZoneInfo(period["time_zone"])
    year = int(period["tax_year"])
    counted: list[tuple[int, date, Decimal]] = []
    without = 0
    for index, line in enumerate(wagers):
        day = local_date(line[_WHEN], zone)
        if day.year != year:
            continue
        if line[_PROFIT] is None:
            without += 1
            continue
        counted.append((index, day, cents(line[_PROFIT])))
    return counted, without


def year_totals(wagers: Sequence[Sequence[Any]], period: Mapping[str, Any]) -> dict[str, Any]:
    """Wagers counted, without an amount, winnings and losses of the tax year: the one
    rule both methods use."""
    counted, without = year_wagers(wagers, period)
    tally = _Tally()
    for _, _, profit in counted:
        tally.add(profit)
    return {
        "counted": counted,
        "without": without,
        "tally": tally,
    }


def _row_profit(row: Sequence[Any]) -> Decimal:
    _, _, profit, stake, payout = row
    if profit is not None:
        return cents(profit)
    if stake is None or payout is None:
        raise ValueError("a statement row needs a profit, or a stake and a payout")
    return cents(payout) - cents(stake)


def _status(tracker: _Tally, statement: _Tally) -> str:
    if tracker.same_split(statement):
        return "match"
    if tracker.net == statement.net:
        return "net_matches"
    return "differs"


def tax_year(
    wagers: Sequence[Sequence[Any]],
    statements: Sequence[Sequence[Any]],
    period: Mapping[str, Any],
    clock: Mapping[str, Any],
) -> dict[str, Any]:
    """``records.tax_year``: winnings, losses and net of the tax year by sportsbook and by
    local day; each sportsbook's statement coverage compared with the tracker to the
    cent; and the uncovered runs of days up to today."""
    zone = ZoneInfo(period["time_zone"])
    year = int(period["tax_year"])
    first, last = date(year, 1, 1), date(year, 12, 31)
    through = min(last, local_date(clock["now"], zone))
    totals = year_totals(wagers, period)
    counted: list[tuple[int, date, Decimal]] = totals["counted"]

    names: dict[str, set[str]] = defaultdict(set)
    tracker_days: dict[str, dict[date, _Tally]] = defaultdict(lambda: defaultdict(_Tally))
    dated_by_placement = 0
    for index, day, profit in counted:
        line = wagers[index]
        names[line[_KEY]].add(line[_NAME])
        tracker_days[line[_KEY]][day].add(profit)
        if line[_DATED_BY] == "placed":
            dated_by_placement += 1

    # Coverage: the dates of the year each key's statements cover.
    covered: dict[str, set[date]] = defaultdict(set)
    statement_days: dict[str, dict[date, _Tally]] = defaultdict(lambda: defaultdict(_Tally))
    for _statement_id, start_text, end_text, books, rows in statements:
        start = max(date.fromisoformat(start_text), first)
        end = min(date.fromisoformat(end_text), last)
        keys = [key for _, key in books]
        for name, key in books:
            names[key].add(name)
        if start <= end:
            span = [start + timedelta(days=n) for n in range((end - start).days + 1)]
            for key in keys:
                already = covered[key].intersection(span)
                if already:
                    raise ValueError("two statements cover one sportsbook on one date")
                covered[key].update(span)
        for row in rows:
            day = date.fromisoformat(row[1])
            if day.year != year:
                continue
            if not (date.fromisoformat(start_text) <= day <= date.fromisoformat(end_text)):
                raise ValueError("a statement row outside its period")
            statement_days[keys[row[0]]][day].add(_row_profit(row))

    shown = {key: min(spellings) for key, spellings in names.items()}
    order = sorted(shown, key=lambda key: (shown[key].casefold(), key))

    out: dict[str, Any] = {
        "tax_year": year,
        "time_zone": period["time_zone"],
        "through": through.isoformat(),
        "totals.wagers": totals["tally"].count,
        "totals.winnings": money_text(totals["tally"].winnings),
        "totals.losses": money_text(totals["tally"].losses),
        "totals.net": money_text(totals["tally"].net),
        "totals.dated_by_placement": dated_by_placement,
        "totals.wagers_without_amount": totals["without"],
    }
    books_out: dict[str, list[Any]] = {name: [] for name in _SPORTSBOOK_FIELDS}
    days_out: dict[str, list[Any]] = {name: [] for name in _DAY_FIELDS}
    missing_out: dict[str, list[Any]] = {name: [] for name in _MISSING_FIELDS}

    for key in order:
        name = shown[key]
        tracker_of = tracker_days.get(key, {})
        statement_of = statement_days.get(key, {})
        days = sorted(set(tracker_of) | set(statement_of))
        whole = _Tally()
        tracker_covered = _Tally()
        statement_covered = _Tally()
        statuses: list[str] = []
        for day in days:
            tracker = tracker_of.get(day, _Tally())
            statement = statement_of.get(day, _Tally())
            whole.count += tracker.count
            whole.winnings += tracker.winnings
            whole.losses += tracker.losses
            is_covered = day in covered[key]
            values: dict[str, Any] = {
                "sportsbook": name,
                "date": day.isoformat(),
                "wagers": tracker.count,
                "winnings": money_text(tracker.winnings),
                "losses": money_text(tracker.losses),
                "net": money_text(tracker.net),
                "covered": is_covered,
                "statement_wagers": None,
                "statement_winnings": None,
                "statement_losses": None,
                "statement_net": None,
                "status": "not_covered",
            }
            if is_covered:
                for target, source in ((tracker_covered, tracker), (statement_covered, statement)):
                    target.count += source.count
                    target.winnings += source.winnings
                    target.losses += source.losses
                status = _status(tracker, statement)
                statuses.append(status)
                values.update(
                    statement_wagers=statement.count,
                    statement_winnings=money_text(statement.winnings),
                    statement_losses=money_text(statement.losses),
                    statement_net=money_text(statement.net),
                    status=status,
                )
            for field in _DAY_FIELDS:
                days_out[field].append(values[field])

        covered_days = len(covered[key])
        if covered_days == 0:
            book_status = "no_statement"
        elif all(s == "match" for s in statuses):
            book_status = "match"
        elif "differs" not in statuses:
            book_status = "net_matches"
        elif tracker_covered.same_split(statement_covered):
            book_status = "total_matches"
        else:
            book_status = "differs"
        book = {
            "sportsbook": name,
            "wagers": whole.count,
            "winnings": money_text(whole.winnings),
            "losses": money_text(whole.losses),
            "net": money_text(whole.net),
            "covered_days": covered_days,
            "tracker_covered_winnings": money_text(tracker_covered.winnings),
            "tracker_covered_losses": money_text(tracker_covered.losses),
            "tracker_covered_net": money_text(tracker_covered.net),
            "statement_wagers": statement_covered.count,
            "statement_winnings": money_text(statement_covered.winnings),
            "statement_losses": money_text(statement_covered.losses),
            "statement_net": money_text(statement_covered.net),
            "difference_winnings": money_text(
                statement_covered.winnings - tracker_covered.winnings
            ),
            "difference_losses": money_text(statement_covered.losses - tracker_covered.losses),
            "difference_net": money_text(statement_covered.net - tracker_covered.net),
            "status": book_status,
        }
        for field in _SPORTSBOOK_FIELDS:
            books_out[field].append(book[field])

        # Missing periods: maximal runs of uncovered dates from 1 January to ``through``.
        run_start: date | None = None
        day = first
        while day <= through + timedelta(days=1):
            uncovered = day <= through and day not in covered[key]
            if uncovered and run_start is None:
                run_start = day
            elif not uncovered and run_start is not None:
                run_end = day - timedelta(days=1)
                inside = sum(
                    tally.count for d, tally in tracker_of.items() if run_start <= d <= run_end
                )
                for field, value in (
                    ("sportsbook", name),
                    ("start", run_start.isoformat()),
                    ("end", run_end.isoformat()),
                    ("days", (run_end - run_start).days + 1),
                    ("wagers", inside),
                ):
                    missing_out[field].append(value)
                run_start = None
            day += timedelta(days=1)

    for field in _SPORTSBOOK_FIELDS:
        out[f"by_sportsbook[*].{field}"] = books_out[field]
    for field in _DAY_FIELDS:
        out[f"days[*].{field}"] = days_out[field]
    for field in _MISSING_FIELDS:
        out[f"missing_periods[*].{field}"] = missing_out[field]
    out["counted[*].line"] = [index for index, _, _ in counted]
    out["counted[*].date"] = [day.isoformat() for _, day, _ in counted]
    return out


def loss_estimate(
    wagers: Sequence[Sequence[Any]],
    period: Mapping[str, Any],
    rules: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """``records.loss_estimate``: the federal rule of the tax year applied to its counted
    wagers (the same rule as ``records.tax_year``): deductible losses are the lesser of
    ``loss_fraction`` times the losses (rounded half up to the cent) and the winnings."""
    year = int(period["tax_year"])
    totals = year_totals(wagers, period)
    tally: _Tally = totals["tally"]
    rule = next(
        (
            r
            for r in rules
            if int(r["first_tax_year"]) <= year
            and (r["last_tax_year"] is None or year <= int(r["last_tax_year"]))
        ),
        None,
    )
    out: dict[str, Any] = {
        "status": "no_rule_for_year",
        "wagers": tally.count,
        "wagers_without_amount": totals["without"],
        "winnings": money_text(tally.winnings),
        "losses": money_text(tally.losses),
        "loss_fraction": None,
        "loss_cap": None,
        "deductible_estimate": None,
        "limited_by": None,
        "checked_on": None,
        "citation": None,
    }
    if rule is None:
        return out
    fraction = Decimal(rule["loss_fraction"])
    loss_cap = (fraction * tally.losses).quantize(CENT, rounding=ROUND_HALF_UP)
    out.update(
        status="estimated",
        loss_fraction=format(fraction, "f"),
        loss_cap=money_text(loss_cap),
        deductible_estimate=money_text(min(loss_cap, tally.winnings)),
        limited_by="winnings" if tally.winnings < loss_cap else "losses",
        checked_on=rule["checked_on"],
        citation=rule["citation"],
    )
    return out
