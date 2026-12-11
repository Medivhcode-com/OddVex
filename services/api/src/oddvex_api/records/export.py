"""The preparer packet (F05): the tax-year report rendered as a PDF, a CSV of days and a
CSV of wagers. It renders :class:`~.service.Built` and computes no figure.

CSV files are UTF-8 with a byte order mark (so spreadsheet programs read the encoding),
CRLF line ends and RFC 4180 quoting. The one free-text cell, the sportsbook, is written
with a leading ``'`` when it starts with ``=``, ``+``, ``-``, ``@``, a tab or a carriage
return, so a spreadsheet does not run it as a formula; amounts are written as the report
has them. The PDF prints every text whole (:mod:`.pdf` wraps, never cuts) and enum values
in words.
"""

from __future__ import annotations

import base64
import csv
import io
from collections.abc import Iterable, Sequence

from . import limits, pdf
from .pdf import Line, text_line
from .schemas import RecordsExportOut, TaxYearReportOut
from .service import Built

DAY_COLUMNS = (
    "tax_year",
    "time_zone",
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
WAGER_COLUMNS = (
    "tax_year",
    "time_zone",
    "date",
    "dated_by",
    "sportsbook",
    "bet_id",
    "bet_type",
    "result",
    "stake",
    "payout",
    "profit",
)
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA) else value


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def days_csv(report: TaxYearReportOut) -> bytes:
    return _csv(
        DAY_COLUMNS,
        (
            (
                report.tax_year,
                report.time_zone,
                safe_text(day.sportsbook),
                day.date.isoformat(),
                day.wagers,
                day.winnings,
                day.losses,
                day.net,
                day.covered,
                day.statement_wagers,
                day.statement_winnings,
                day.statement_losses,
                day.statement_net,
                day.status,
            )
            for day in report.days
        ),
    )


def wagers_csv(built: Built) -> bytes:
    report = built.report
    rows = []
    for index, local in built.counted:
        wager = built.wagers[index]
        rows.append(
            (
                report.tax_year,
                report.time_zone,
                local,
                wager.dated_by,
                safe_text(wager.sportsbook),
                wager.id,
                wager.bet_type,
                wager.result,
                wager.stake,
                wager.payout,
                wager.profit,
            )
        )
    return _csv(WAGER_COLUMNS, rows)


# ------------------------------------------------------------------------ PDF
def _row(columns: Sequence[int], values: Sequence[object], bold: bool = False) -> Line:
    return Line(tuple((x, _cell(v)) for x, v in zip(columns, values, strict=True)), bold)


def _indented(text: str, bold: bool = False) -> Line:
    return Line(((_INDENT, text),), bold)


#: Text of any length (a sportsbook name, a statement label, a sentence) gets a line of its
#: own across the page, so it wraps whole; table columns hold only dates, counts, amounts
#: and status words, each column wide enough for the widest value of its kind
#: (``-999999999999.99``, the largest stored amount, fits a money column on one row; a
#: larger sum wraps within its column and is still printed whole).
_INDENT = 12
_TOTALS = (0, 230)
_BOOK = (_INDENT, 130, 176, 276, 376)
_MISSING = (_INDENT, 100, 188, 240)
_STATEMENTS = (_INDENT, 190, 270)
_DAYS = (0, 54, 82, 166, 250, 334, 366, 450)

KIND_WORDS = {
    "sportsbook_statement": "Sportsbook statement",
    "tracker_csv": "Another tracker's export",
}
BOOK_STATUS_WORDS = {
    "match": "Matches the statement",
    "net_matches": "Net matches; some days split differently",
    "total_matches": "Totals match; some days differ (dated in another time zone?)",
    "differs": "Differs from the statement",
    "no_statement": "No statement imported",
}
LIMITED_BY_WORDS = {
    "winnings": "the winnings",
    "losses": "the loss cap",
}
DAY_STATUS_WORDS = {
    "match": "Matches",
    "net_matches": "Net matches",
    "differs": "Differs",
    "not_covered": "No statement",
}
STATUS_KEY = (
    "Day status: Matches; Net matches (the net matches the statement, winnings and losses "
    "split differently); Differs; No statement (no statement covers the day). Statuses "
    "compare amounts, not the number of lines: a statement may list a day as one line, or "
    "leave out a push or void that moves no money. The day tables give the statement's net "
    "of each day; the days CSV also gives its winnings and losses of each day."
)


def packet_lines(report: TaxYearReportOut) -> list[Line]:
    """Every line of the PDF, in order. Each text is whole; :mod:`.pdf` wraps it."""
    lines: list[Line] = [
        text_line(f"OddVex records packet: Tax year {report.tax_year}", bold=True),
        text_line(
            f"Time zone {report.time_zone}. Prepared {report.as_of.isoformat()}. "
            f"Missing periods are counted through {report.through.isoformat()}."
        ),
        text_line("These are records of your own settled bets, not a tax return or tax advice."),
        text_line("Amounts are in US dollars. Losses are shown as positive amounts."),
        text_line(report.note),
        text_line(STATUS_KEY),
        text_line(""),
        text_line("Totals", bold=True),
    ]
    t = report.totals
    for label, value in (
        ("Bets counted", t.wagers),
        ("Winnings", t.winnings),
        ("Losses", t.losses),
        ("Net", t.net),
        ("Bets dated by placement", t.dated_by_placement),
        ("Settled bets without an amount (left out)", t.wagers_without_amount),
    ):
        lines.append(_row(_TOTALS, (label, value)))
    lines.extend([text_line(""), text_line("By sportsbook", bold=True)])
    lines.append(_row(_BOOK, ("", "Bets", "Winnings", "Losses", "Net"), True))
    for book in report.by_sportsbook:
        lines.append(text_line(book.sportsbook, bold=True))
        lines.append(
            _row(_BOOK, ("Tracker, all days", book.wagers, book.winnings, book.losses, book.net))
        )
        lines.append(
            _row(
                _BOOK,
                (
                    "Tracker, covered days",
                    "",
                    book.tracker_covered_winnings,
                    book.tracker_covered_losses,
                    book.tracker_covered_net,
                ),
            )
        )
        lines.append(
            _row(
                _BOOK,
                (
                    "Statement lines",
                    book.statement_wagers,
                    book.statement_winnings,
                    book.statement_losses,
                    book.statement_net,
                ),
            )
        )
        lines.append(
            _row(
                _BOOK,
                (
                    "Difference",
                    "",
                    book.difference_winnings,
                    book.difference_losses,
                    book.difference_net,
                ),
            )
        )
        lines.append(
            _indented(f"{BOOK_STATUS_WORDS[book.status]}. Covered days: {book.covered_days}.")
        )
    lines.extend([text_line(""), text_line("Missing periods (no statement)", bold=True)])
    if not report.missing_periods:
        lines.append(text_line("None."))
    else:
        lines.append(_row(_MISSING, ("From", "To", "Days", "Bets"), True))
    current: str | None = None
    for gap in report.missing_periods:
        if gap.sportsbook != current:
            current = gap.sportsbook
            lines.append(text_line(gap.sportsbook, bold=True))
        lines.append(
            _row(_MISSING, (gap.start.isoformat(), gap.end.isoformat(), gap.days, gap.wagers))
        )
    lines.extend([text_line(""), text_line("Statements", bold=True)])
    if not report.statements:
        lines.append(text_line("None imported."))
    else:
        lines.append(_row(_STATEMENTS, ("Kind", "From", "To"), True))
    for st in report.statements:
        lines.append(text_line(st.label, bold=True))
        lines.append(
            _row(
                _STATEMENTS,
                (KIND_WORDS[st.kind], st.period_start.isoformat(), st.period_end.isoformat()),
            )
        )
    current = None
    for day in report.days:
        if day.sportsbook != current:
            current = day.sportsbook
            lines.extend([text_line(""), text_line(f"Days at {day.sportsbook}", bold=True)])
            lines.append(
                _row(
                    _DAYS,
                    ("Date", "Bets", "Winnings", "Losses", "Net", "Lines", "Stmt net", "Status"),
                    True,
                )
            )
        lines.append(
            _row(
                _DAYS,
                (
                    day.date.isoformat(),
                    day.wagers,
                    day.winnings,
                    day.losses,
                    day.net,
                    day.statement_wagers,
                    day.statement_net,
                    DAY_STATUS_WORDS[day.status],
                ),
            )
        )
    estimate = report.estimate
    if estimate is not None:
        lines.extend([text_line(""), text_line(estimate.label, bold=True)])
        lines.append(
            text_line(
                f"Computed {estimate.as_of.isoformat()} from {estimate.wagers} bets; "
                f"{estimate.wagers_without_amount} settled bets without an amount left out."
            )
        )
        if estimate.status == "estimated":
            rows: tuple[tuple[str, object], ...] = (
                ("Winnings", estimate.winnings),
                ("Losses", estimate.losses),
                ("Loss fraction", estimate.loss_fraction),
                ("Loss cap", estimate.loss_cap),
                ("Deductible losses (estimate)", estimate.deductible_estimate),
                (
                    "Limited by",
                    LIMITED_BY_WORDS[estimate.limited_by] if estimate.limited_by else "",
                ),
            )
            for name, shown in rows:
                lines.append(_row(_TOTALS, (name, shown)))
        if estimate.citation:
            lines.append(text_line(f"Rule: {estimate.citation}."))
        if estimate.checked_on:
            lines.append(text_line(f"Rule last checked {estimate.checked_on.isoformat()}."))
        lines.append(text_line(estimate.explanation))
    return lines


def packet_pdf(report: TaxYearReportOut) -> bytes:
    return pdf.render(
        packet_lines(report),
        title=f"OddVex records, tax year {report.tax_year}",
        max_pages=limits.MAX_PDF_PAGES,
    )


def export_file(built: Built, file_format: str) -> RecordsExportOut:
    year = built.report.tax_year
    if file_format == "pdf":
        content, name, media = (
            packet_pdf(built.report),
            f"oddvex-records-{year}.pdf",
            "application/pdf",
        )
    elif file_format == "csv_days":
        content, name, media = days_csv(built.report), f"oddvex-records-{year}-days.csv", "text/csv"
    else:
        content, name, media = wagers_csv(built), f"oddvex-records-{year}-wagers.csv", "text/csv"
    return RecordsExportOut(
        filename=name,
        media_type=media,  # type: ignore[arg-type]
        content_base64=base64.b64encode(content).decode("ascii"),
    )
