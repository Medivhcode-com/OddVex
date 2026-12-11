"""Statement import (F05): the one parser that decides what may be stored, and the only
writer of ``records_statements`` and ``records_statement_rows``.

A file is all or nothing: one row that cannot be read refuses the whole file (422
``statement_invalid`` with up to 20 problems, each as file line, column and code). With
the user's row held FOR UPDATE, the per-account limits are counted and the overlap rule is
checked: a sportsbook can be covered by at most one statement on any date, so no day is
ever counted twice. Imported files are the user's own records (hard rule 5); the raw
text is never kept, nor any column that is not mapped.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import Bet, RecordsStatement, RecordsStatementRow, User
from ..deps import write_audit
from ..errors import ApiError, not_found
from ..textnorm import fold
from . import limits
from .schemas import StatementHeadersOut, StatementImportIn, StatementOut

_MAX_AMOUNT = Decimal(limits.MAX_AMOUNT)
_EARLIEST = date.fromisoformat(limits.EARLIEST_DATE)
_AMOUNT = re.compile(
    r"^(?P<sign>[+-])?(?P<open>\()?\$?(?P<whole>\d{1,3}(?:,\d{3})+|\d+)"
    r"(?:\.(?P<cents>\d+))?(?P<close>\))?$"
)
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")
_US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:[T ].*)?$")


@dataclass
class _Problems:
    found: list[dict[str, Any]] = field(default_factory=list)
    count: int = 0

    def add(self, row: int | None, column: str | None, code: str) -> None:
        self.count += 1
        if len(self.found) < limits.MAX_LISTED_ERRORS:
            self.found.append({"row": row, "column": column, "code": code})

    def raise_if_any(self) -> None:
        if self.count:
            raise ApiError(
                422,
                "statement_invalid",
                "Some rows could not be read. Nothing was saved.",
                details={"error_count": self.count, "errors": self.found},
            )


@dataclass(frozen=True, slots=True)
class ParsedRow:
    book: int
    settled_on: date
    profit: Decimal | None
    stake: Decimal | None
    payout: Decimal | None


# ---------------------------------------------------------------------- parsing
def _records(text: str, delimiter: str, problems: _Problems) -> tuple[list[str], list[Any]]:
    """The trimmed header and ``(file line, cells)`` per data row, blank lines left out."""
    if text.startswith("﻿"):
        text = text[1:]
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header: list[str] | None = None
    rows: list[tuple[int, list[str]]] = []
    try:
        for cells in reader:
            if not cells or all(not cell.strip() for cell in cells):
                continue
            if header is None:
                header = [cell.strip() for cell in cells]
                if len(header) > limits.MAX_COLUMNS:
                    problems.add(reader.line_num, None, "too_many_columns")
                    problems.raise_if_any()
                continue
            if len(rows) >= limits.MAX_ROWS_PER_STATEMENT:
                problems.add(reader.line_num, None, "too_many_rows")
                problems.raise_if_any()
            rows.append((reader.line_num, cells))
    except csv.Error:
        problems.add(reader.line_num, None, "csv_unreadable")
        problems.raise_if_any()
    if header is None:
        problems.add(None, None, "header_missing")
        problems.raise_if_any()
    assert header is not None
    return header, rows


def read_headers(text: str, delimiter: str) -> StatementHeadersOut:
    problems = _Problems()
    header, rows = _records(text, delimiter, problems)
    return StatementHeadersOut(headers=header, data_rows=len(rows))


def parse_date(text: str, date_format: str) -> date | None:
    match = (_ISO if date_format == "iso" else _US).match(text.strip())
    if match is None:
        return None
    a, b, c = (int(part) for part in match.groups())
    year, month, day = (a, b, c) if date_format == "iso" else (c, a, b)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_amount(text: str) -> tuple[Decimal | None, str | None]:
    """The amount in a cell, or the problem code."""
    match = _AMOUNT.match(text.replace(" ", ""))
    if match is None:
        return None, "amount_unreadable"
    sign, opened, whole, cents, closed = match.group("sign", "open", "whole", "cents", "close")
    if (opened is None) != (closed is None) or (opened is not None and sign is not None):
        return None, "amount_unreadable"
    if cents is not None and len(cents) > 2:
        return None, "amount_not_cents"
    try:
        value = Decimal(whole.replace(",", "") + "." + (cents or "0"))
    except InvalidOperation:  # pragma: no cover - the pattern admits only digits
        return None, "amount_unreadable"
    if value > _MAX_AMOUNT:
        return None, "amount_out_of_range"
    negative = sign == "-" or opened is not None
    return (-value if negative else value), None


def _sportsbook_problem(name: str) -> str | None:
    if not name:
        return "sportsbook_missing"
    if len(name) > limits.SPORTSBOOK_CHARACTERS or len(fold(name)) > limits.MAX_KEY_CHARACTERS:
        return "sportsbook_too_long"
    return None


def parse_statement(body: StatementImportIn) -> tuple[list[list[str]], list[ParsedRow]]:
    """The file's sportsbooks as ``[[name, key], ...]`` and its rows, or 422."""
    problems = _Problems()
    if body.sportsbook is not None:
        code = _sportsbook_problem(body.sportsbook.strip())
        if code:
            problems.add(None, "sportsbook", code)
            problems.raise_if_any()
    if body.period_start < _EARLIEST:
        problems.add(None, "period_start", "period_too_early")
    if (body.period_end - body.period_start).days + 1 > limits.MAX_PERIOD_DAYS:
        problems.add(None, "period_end", "period_too_long")
    problems.raise_if_any()

    header, rows = _records(body.csv, body.delimiter, problems)
    mapped: dict[str, int] = {}
    for role, name in body.columns.model_dump().items():
        if name is None:
            continue
        hits = [index for index, cell in enumerate(header) if cell == name.strip()]
        if not hits:
            problems.add(None, name, "header_missing")
        elif len(hits) > 1:
            problems.add(None, name, "header_duplicate")
        else:
            mapped[role] = hits[0]
    problems.raise_if_any()

    # sportsbook key -> (book index, smallest spelling)
    keys: dict[str, int] = {}
    spellings: list[str] = []
    if body.sportsbook is not None:
        fixed = body.sportsbook.strip()
        keys[fold(fixed)] = 0
        spellings.append(fixed)
    parsed: list[ParsedRow] = []
    for line, cells in rows:
        if len(cells) != len(header):
            problems.add(line, None, "row_shape")
            continue
        values: dict[str, str] = {}
        for role, index in mapped.items():
            cell = cells[index].strip()
            if len(cell) > limits.MAX_CELL_CHARACTERS:
                problems.add(line, header[index], "field_too_long")
                cell = ""
            values[role] = cell
        settled_on = parse_date(values["date"], body.date_format)
        if settled_on is None:
            problems.add(line, header[mapped["date"]], "date_unreadable")
        elif not body.period_start <= settled_on <= body.period_end:
            problems.add(line, header[mapped["date"]], "date_outside_period")
        amounts: dict[str, Decimal | None] = {"profit": None, "stake": None, "payout": None}
        for role in ("profit", "stake", "payout"):
            if role not in mapped:
                continue
            value, code = parse_amount(values[role])
            if code is None and role != "profit" and value is not None and value < 0:
                code = "amount_negative"
            if code is not None:
                problems.add(line, header[mapped[role]], code)
            amounts[role] = value
        book = 0
        if "sportsbook" in mapped:
            name = values["sportsbook"]
            code = _sportsbook_problem(name)
            if code is not None:
                problems.add(line, header[mapped["sportsbook"]], code)
            else:
                key = fold(name)
                if key not in keys:
                    keys[key] = len(spellings)
                    spellings.append(name)
                book = keys[key]
                spellings[book] = min(spellings[book], name)
        if problems.count == 0 and settled_on is not None:
            parsed.append(ParsedRow(book, settled_on, **amounts))
    if len(keys) > limits.MAX_BOOKS_PER_STATEMENT:
        problems.add(None, "sportsbook", "too_many_sportsbooks")
    problems.raise_if_any()
    books = [[spellings[index], key] for key, index in keys.items()]
    if stored_books_size(books) > limits.MAX_BOOKS_JSON_CHARACTERS:
        problems.add(None, "sportsbook", "sportsbook_too_long")
        problems.raise_if_any()
    if not parsed and body.sportsbook is None:
        raise ApiError(
            422,
            "statement_empty",
            "The file has no wager lines. A file with none is accepted only for one "
            "named sportsbook, to say it had no bets in the period.",
        )
    return books, parsed


def stored_books_size(books: list[list[str]]) -> int:
    """Characters of ``books`` as the JSON column stores it (``json.dumps`` defaults, as
    SQLAlchemy's ``JSON`` type writes it on SQLite and PostgreSQL: non-ASCII escaped)."""
    return len(json.dumps(books))


# ---------------------------------------------------------------------- writing
def _overlap(a: RecordsStatement, start: date, end: date) -> bool:
    return a.period_start <= end and start <= a.period_end


def stored_rows(db: Session, user_id: str) -> int:
    """Statement lines the account holds: the one count the import limit and the overview
    both use (counted by the database, no figure of the report)."""
    return int(
        db.scalar(
            select(func.coalesce(func.sum(RecordsStatement.row_count), 0)).where(
                RecordsStatement.user_id == user_id
            )
        )
        or 0
    )


def import_statement(
    db: Session, request: Request, user_id: str, body: StatementImportIn, today: date
) -> StatementOut:
    """Parse, check the limits and the overlap rule with the user's row held, store,
    audit and commit. Answers 422 for a file that cannot be read, 409 over a limit or on
    an overlap."""
    if body.period_end > today:
        raise ApiError(
            422,
            "statement_invalid",
            "The period cannot end after today. Nothing was saved.",
            details={
                "error_count": 1,
                "errors": [{"row": None, "column": "period_end", "code": "period_in_future"}],
            },
        )
    books, rows = parse_statement(body)
    db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    existing = list(
        db.scalars(
            select(RecordsStatement)
            .where(RecordsStatement.user_id == user_id)
            .order_by(RecordsStatement.period_start, RecordsStatement.id)
        )
    )
    used_rows = stored_rows(db, user_id)
    new_keys = {key for _, key in books}
    account_keys = {key for st in existing for _, key in st.books} | new_keys
    if (
        len(existing) >= limits.MAX_STATEMENTS
        or used_rows + len(rows) > limits.MAX_ROWS
        or len(account_keys) > limits.MAX_BOOKS_PER_ACCOUNT
    ):
        raise ApiError(
            409,
            "statement_limit_reached",
            "Your account holds as many statements, statement lines or sportsbooks as it "
            "can. Delete a statement first.",
            details={
                "statements": limits.MAX_STATEMENTS,
                "rows": limits.MAX_ROWS,
                "sportsbooks": limits.MAX_BOOKS_PER_ACCOUNT,
            },
        )
    for other in existing:
        shared = new_keys.intersection(key for _, key in other.books)
        if shared and _overlap(other, body.period_start, body.period_end):
            name = next(n for n, k in other.books if k in shared)
            raise ApiError(
                409,
                "statement_overlaps",
                f"Another statement already covers {name} for part of this period. Delete "
                "it first, or choose another period.",
                details={"statement_id": other.id, "sportsbook": name},
            )
    statement = RecordsStatement(
        user_id=user_id,
        kind=body.kind,
        label=body.label.strip() or body.label,
        sportsbook=body.sportsbook.strip() if body.sportsbook is not None else None,
        books=books,
        period_start=body.period_start,
        period_end=body.period_end,
        row_count=len(rows),
    )
    db.add(statement)
    db.flush()
    db.add_all(
        RecordsStatementRow(
            statement_id=statement.id,
            book=row.book,
            settled_on=row.settled_on,
            profit=row.profit,
            stake=row.stake,
            payout=row.payout,
        )
        for row in rows
    )
    out = statement_outs(db, user_id, [statement])[0]
    write_audit(
        db,
        request,
        "records.statement.import",
        user_id=user_id,
        entity_type="records_statement",
        entity_id=statement.id,
        details={"rows": len(rows), "kind": body.kind},
    )
    db.commit()
    return out


def delete_statement(db: Session, request: Request, user_id: str, statement_id: str) -> None:
    statement = db.scalar(
        select(RecordsStatement).where(
            RecordsStatement.id == statement_id, RecordsStatement.user_id == user_id
        )
    )
    if statement is None:
        raise not_found("Statement", statement_id)
    db.delete(statement)
    write_audit(
        db,
        request,
        "records.statement.delete",
        user_id=user_id,
        entity_type="records_statement",
        entity_id=statement_id,
    )
    db.commit()


def tracker_keys(db: Session, user_id: str) -> set[str]:
    return {
        key
        for key in db.scalars(select(Bet.sportsbook_key).where(Bet.user_id == user_id).distinct())
        if key is not None
    }


def statement_outs(
    db: Session, user_id: str, statements: Sequence[RecordsStatement]
) -> list[StatementOut]:
    known = tracker_keys(db, user_id) if statements else set()
    return [
        StatementOut(
            id=st.id,
            label=st.label,
            kind=st.kind,  # type: ignore[arg-type]
            sportsbook=st.sportsbook,
            sportsbooks=[name for name, _ in st.books],
            unmatched_sportsbooks=[name for name, key in st.books if key not in known],
            period_start=st.period_start,
            period_end=st.period_end,
            rows=st.row_count,
            created_at=st.created_at,
        )
        for st in statements
    ]
