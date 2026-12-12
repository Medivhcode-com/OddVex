"""The tracker's own CSV format, ``oddvex-bets-csv-1`` (F15): export and import.

RFC 4180 (comma, ``"`` quoting, CRLF), UTF-8 with a byte order mark at the start of the
first page. One row per bet; 238 columns: 13 bet columns, ``tag_1`` to ``tag_5``, then 20
leg groups of 11 columns. Values are the stored values as text: money with 2 places,
prices with 6, a line with 2, times as ``YYYY-MM-DDTHH:MM:SS.ffffffZ``, text exactly as
stored. A text cell that a spreadsheet would read as a formula gets one ``'`` in front;
the import removes it again.

**One rule for the import:** it accepts exactly what storage holds, so a row the export
writes imports again when it fits in one request part (64 KiB; a bet of 20 long legs and
notes of characters JSON escapes can need more) and its bet passes the storage checks (a
bet stored before a check existed, such as a pending bet with a 0.00 stake, does not). Its
row model is built from the column limits and the storage checks (``bets/storage.py``) and
the invariants ``sync/service._to_bet`` enforces, never from the request schema of ``POST
/v1/bets``, which is narrower than storage. Numbers are read as ``Decimal`` text, text is
stored exactly as written, and structured leg fields are stored as exported, without a
look-up against the data provider.

Every ordering is by code point: the export pages on ``(placed_at, key, id)`` with
``COLLATE "C"`` on PostgreSQL (SQLite compares bytes); tag names are sorted in Python.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from ..bets import service as bets_service
from ..bets.storage import (
    MAX_STORED_MONEY,
    MAX_STORED_ODDS,
    MIN_STORED_ODDS,
    MIN_STORED_STAKE,
    check_payout_fits,
)
from ..db import Bet, BetLeg, BetTag, BetTagLink
from ..entitlements.service import Access
from ..errors import ApiError
from ..provenance.records import Recorder
from ..quant import BET_RESULTS, LEG_RESULTS, QuantError, valid_outcome_keys
from ..quant.grading import GRADEABLE_MARKETS
from ..sync.registry import RESERVED_KEY
from ..textnorm import fold
from . import copy, limits
from .limits import MAX_IMPORT_ROWS, MAX_PROBLEMS, MAX_TAGS_PER_BET
from .names import clean_name
from .service import add_links, check_room, lock_user

FORMAT = "oddvex-bets-csv-1"
FILENAME = "oddvex-bets.csv"
BOM = "﻿"
MAX_LEGS = 20
BET_COLUMNS = (
    "bet_id",
    "placed_at",
    "bet_type",
    "sportsbook",
    "stake",
    "odds_decimal",
    "odds_source",
    "status",
    "result",
    "payout",
    "profit",
    "settled_at",
    "notes",
)
TAG_COLUMNS = tuple(f"tag_{n}" for n in range(1, MAX_TAGS_PER_BET + 1))
LEG_FIELDS = (
    "selection",
    "market",
    "league",
    "event_id",
    "event_label",
    "line",
    "outcome_key",
    "odds_decimal",
    "closing_odds_decimal",
    "closing_opposite_odds_decimal",
    "result",
)
LEG_COLUMNS = tuple(f"leg{n}_{name}" for n in range(1, MAX_LEGS + 1) for name in LEG_FIELDS)
HEADER = (*BET_COLUMNS, *TAG_COLUMNS, *LEG_COLUMNS)

#: Characters a spreadsheet may read as the start of a formula, in their ASCII and their
#: full-width forms (U+FF1D, U+FF0B, U+FF0D, U+FF20): a cell is escaped when one comes first
#: once leading whitespace is skipped, or when it starts with whitespace a spreadsheet can
#: take as a formula start (tab, carriage return) or with the escape itself.
_FORMULA_CHARACTERS = ("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_FORMULA_START = ("\t", "\r", "'")
_BET_TYPES = ("straight", "parlay", "sgp", "future")
_OUTCOME_KEYS = frozenset({"home", "away", "draw", "over", "under"})
_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
_MONEY = re.compile(r"-?\d{1,12}(\.\d{1,2})?")
_PRICE = re.compile(r"\d{1,10}(\.\d{1,6})?")
_LINE = re.compile(r"-?\d{1,8}(\.\d{1,2})?")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})")
_CURSOR = re.compile(
    r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z)~([A-Za-z0-9_-]{1,120})~([A-Za-z0-9_-]{1,32})"
)
#: Column lengths of the text columns (``db/models.py``). ``notes`` is a ``Text`` column;
#: every other writer stores at most 2,000 characters in it (``BetCreate``, ``BetUpdate``;
#: a sync sets none), so the import holds it to that too, which bounds an export page.
_TEXT_LENGTH = {
    "notes": 2000,
    "sportsbook": 80,
    "selection": 200,
    "market": 40,
    "league": 32,
    "event_id": 64,
    "event_label": 200,
}
_PRICE_ONE = Decimal("1.000000")


# ---------------------------------------------------------------------- export
def _starts_like_a_formula(text: str) -> bool:
    return text.startswith(_FORMULA_START) or text.lstrip().startswith(_FORMULA_CHARACTERS)


def escape(text: str) -> str:
    """A text cell as written: one ``'`` in front when it starts like a formula."""
    return "'" + text if _starts_like_a_formula(text) else text


def unescape(text: str) -> str:
    """The inverse of :func:`escape`."""
    if text.startswith("'") and _starts_like_a_formula(text[1:]):
        return text[1:]
    return text


def _time(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _num(value: Decimal | None, places: int) -> str:
    return "" if value is None else f"{value:.{places}f}"


def _text(value: str | None) -> str:
    return "" if value is None else escape(value)


def export_key(bet: Bet) -> str:
    """The ``bet_id`` column: the file's own id for a bet that came from a CSV import."""
    if bet.external_provider == RESERVED_KEY and bet.external_bet_id:
        return bet.external_bet_id
    return bet.id


def row_of(bet: Bet, tag_names: Sequence[str]) -> list[str]:
    cells = [
        # Escaped as every text cell is: a file's own id may start with ``-``.
        escape(export_key(bet)),
        _time(bet.placed_at),
        bet.bet_type,
        _text(bet.sportsbook),
        _num(bet.stake, 2),
        _num(bet.odds_decimal, 6),
        bet.odds_source,
        bet.status,
        bet.result or "",
        _num(bet.payout, 2),
        _num(bet.profit, 2),
        _time(bet.settled_at),
        _text(bet.notes),
    ]
    cells += [escape(name) for name in tag_names] + [""] * (MAX_TAGS_PER_BET - len(tag_names))
    for leg in bet.legs[:MAX_LEGS]:
        cells += [
            _text(leg.selection),
            _text(leg.market),
            _text(leg.league),
            _text(leg.event_id),
            _text(leg.event_label),
            _num(leg.line, 2),
            leg.outcome_key or "",
            _num(leg.odds_decimal, 6),
            _num(leg.closing_odds_decimal, 6),
            _num(leg.closing_opposite_odds_decimal, 6),
            leg.result or "",
        ]
    cells += [""] * (len(HEADER) - len(cells))
    return cells


def _write(rows: Sequence[Sequence[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerows(rows)
    return buffer.getvalue()


def _key_column(db: Session) -> tuple[Any, Any]:
    key: Any = case(
        (
            and_(Bet.external_provider == RESERVED_KEY, Bet.external_bet_id.is_not(None)),
            Bet.external_bet_id,
        ),
        else_=Bet.id,
    )
    ident: Any = Bet.id
    if db.get_bind().dialect.name == "postgresql":
        # Code-point order whatever the database's collation (section 2.6 of the note).
        key, ident = key.collate("C"), Bet.id.collate("C")
    return key, ident


def invalid_cursor() -> ApiError:
    return ApiError(422, "invalid_cursor", copy.INVALID_CURSOR)


@dataclass(frozen=True, slots=True)
class Page:
    rows: int
    next_cursor: str | None
    text: str


def export_page(db: Session, user_id: str, cursor: str | None, size: int | None = None) -> Page:
    """One page of the export: ``size`` bets (default :data:`~.limits.EXPORT_PAGE`, read
    when called) ordered by ``(placed_at, key, id)``."""
    size = size or limits.EXPORT_PAGE
    key, ident = _key_column(db)
    query = select(Bet).where(Bet.user_id == user_id)
    if cursor is not None:
        found = _CURSOR.fullmatch(cursor)
        if found is None:
            raise invalid_cursor()
        try:
            placed = datetime.strptime(found.group(1), "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
        except ValueError:
            raise invalid_cursor() from None
        after_key, after_id = found.group(2), found.group(3)
        query = query.where(
            or_(
                Bet.placed_at > placed,
                and_(
                    Bet.placed_at == placed,
                    or_(key > after_key, and_(key == after_key, ident > after_id)),
                ),
            )
        )
    bets = list(db.scalars(query.order_by(Bet.placed_at, key, ident).limit(size + 1)))
    more = len(bets) > size
    bets = bets[:size]
    names = _tag_names(db, user_id, [bet.id for bet in bets])
    rows = [row_of(bet, names.get(bet.id, [])) for bet in bets]
    text = _write(rows)
    if cursor is None:
        text = BOM + _write([HEADER]) + text
    next_cursor = None
    if more and bets:
        last = bets[-1]
        next_cursor = f"{_time(last.placed_at)}~{export_key(last)}~{last.id}"
    return Page(len(bets), next_cursor, text)


def _tag_names(db: Session, user_id: str, bet_ids: Sequence[str]) -> dict[str, list[str]]:
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)
    if not bet_ids:
        return {}
    for bet_id, name, key in db.execute(
        select(BetTagLink.bet_id, BetTag.name, BetTag.name_key)
        .join(BetTag, BetTag.id == BetTagLink.tag_id)
        .where(BetTagLink.user_id == user_id, BetTagLink.bet_id.in_(bet_ids))
    ):
        found[bet_id].append((key, name))
    return {bet_id: [name for _, name in sorted(pairs)] for bet_id, pairs in found.items()}


# ---------------------------------------------------------------------- import
@dataclass(slots=True)
class Problem:
    row: int
    column: str
    code: str
    message: str | None = None

    def out(self) -> dict[str, Any]:
        message = self.message or copy.CSV_PROBLEMS[self.code]
        if self.code == "too_many_rows":
            message = message.format(limit=MAX_IMPORT_ROWS)
        return {"row": self.row, "column": self.column, "code": self.code, "message": message}


class _Row:
    """One data record being read: its cells by column, and where its problems go."""

    def __init__(self, cells: dict[str, str], row: int, problems: list[Problem]) -> None:
        self.cells = cells
        self.row = row
        self.problems = problems
        self.failed = False

    def fail(self, column: str, code: str, message: str | None = None) -> None:
        self.failed = True
        self.problems.append(Problem(self.row, column, code, message))

    def raw(self, column: str) -> str:
        return self.cells.get(column, "")

    def key(self) -> str:
        """The ``bet_id`` cell without its formula escape (the export escapes it)."""
        return unescape(self.raw("bet_id"))

    def text(self, column: str, length: int | None, *, required: bool = False) -> str | None:
        value = unescape(self.raw(column))
        if "\x00" in value:
            self.fail(column, "nul_character")
            return None
        if length is not None and len(value) > length:
            self.fail(column, "too_long")
            return None
        if not value:
            if required:
                self.fail(column, "required")
            return None
        return value

    def choice(self, column: str, allowed: Sequence[str], *, required: bool = True) -> str | None:
        value = self.raw(column)
        if not value:
            if required:
                self.fail(column, "required")
            return None
        if value not in allowed:
            self.fail(column, "invalid_value")
            return None
        return value

    def number(self, column: str, pattern: re.Pattern[str]) -> Decimal | None:
        value = self.raw(column)
        if not value:
            return None
        if pattern.fullmatch(value) is None:
            self.fail(column, "invalid_number")
            return None
        try:
            return Decimal(value)
        except InvalidOperation:  # pragma: no cover - the pattern admits only numbers
            self.fail(column, "invalid_number")
            return None

    def price(self, column: str, settled: bool) -> Decimal | None:
        value = self.number(column, _PRICE)
        if value is None:
            return None
        lowest = _PRICE_ONE if settled else MIN_STORED_ODDS
        if value > MAX_STORED_ODDS or value < lowest:
            self.fail(column, "out_of_range")
            return None
        return value

    def time(self, column: str) -> datetime | None:
        value = self.raw(column)
        if not value:
            return None
        if _TIME.fullmatch(value) is None:
            self.fail(column, "invalid_time")
            return None
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except (ValueError, OverflowError):
            self.fail(column, "invalid_time")
            return None
        return moment


@dataclass(slots=True)
class Parsed:
    """A row that passed every check: the bet to add (unless it is a duplicate) and its tags."""

    key: str
    bet: Bet
    tags: list[tuple[str, str]] = field(default_factory=list)  # (name, name_key)


def _legs(row: _Row, settled: bool) -> list[BetLeg] | None:
    legs: list[BetLeg] = []
    ended = False
    for n in range(1, MAX_LEGS + 1):
        columns = {name: f"leg{n}_{name}" for name in LEG_FIELDS}
        if not any(row.raw(column) for column in columns.values()):
            ended = True
            continue
        if ended or not row.raw(columns["odds_decimal"]):
            row.fail(columns["odds_decimal"], "invalid_leg")
            continue
        selection = row.text(columns["selection"], _TEXT_LENGTH["selection"])
        market = row.text(columns["market"], _TEXT_LENGTH["market"])
        league = row.text(columns["league"], _TEXT_LENGTH["league"])
        event_id = row.text(columns["event_id"], _TEXT_LENGTH["event_id"])
        event_label = row.text(columns["event_label"], _TEXT_LENGTH["event_label"])
        line = row.number(columns["line"], _LINE)
        outcome_key = row.choice(columns["outcome_key"], sorted(_OUTCOME_KEYS), required=False)
        odds = row.price(columns["odds_decimal"], settled)
        closing = row.price(columns["closing_odds_decimal"], settled)
        opposite = row.price(columns["closing_opposite_odds_decimal"], settled)
        result = row.choice(columns["result"], sorted(LEG_RESULTS), required=False)
        if outcome_key is not None:
            # The offline checks of ``bets/service`` for a structured leg (an event, a
            # gradeable market, a valid outcome and, for a spread or total, a line); the
            # event is not looked up again (it was when the leg was first stored, and the
            # provider may have dropped it since).
            market_key = fold(market or "")
            allowed = set(valid_outcome_keys(market_key, True)) | set(
                valid_outcome_keys(market_key)
            )
            if (
                not event_id
                or market_key not in GRADEABLE_MARKETS
                or outcome_key not in allowed
                or (market_key != "moneyline" and line is None)
            ):
                row.fail(columns["outcome_key"], "invalid_structured_leg")
        if odds is None:
            continue
        legs.append(
            BetLeg(
                position=len(legs),
                selection=selection or "",
                market=market or "",
                league=league,
                event_id=event_id,
                event_label=event_label,
                line=line,
                outcome_key=outcome_key,
                odds_decimal=odds,
                closing_odds_decimal=closing,
                closing_opposite_odds_decimal=opposite,
                result=result,
            )
        )
    if not legs and not row.failed:
        row.fail("leg1_odds_decimal", "invalid_leg")
    return None if row.failed else legs


def _sport(legs: Sequence[BetLeg]) -> str:
    """The bet's sport from its legs, as ``sync/service._to_bet`` derives it."""
    leagues = {leg.league for leg in legs if leg.league}
    return next(iter(leagues)) if len(leagues) == 1 else ("multi" if leagues else "unknown")


def _row_to_bet(row: _Row, user_id: str, record: Recorder) -> Parsed | None:
    """The bet a row describes, built directly as ``sync/service._to_bet`` builds one (it
    writes ``payout``, ``profit`` and ``settle_record`` through
    ``tracker.imported_settlement``), or ``None`` with the row's problems recorded."""
    key = row.key()
    if not key:
        row.fail("bet_id", "required")
    elif _ID.fullmatch(key) is None:
        row.fail("bet_id", "invalid_id")
    status = row.choice("status", ("pending", "settled"))
    settled = status == "settled"
    placed_at = row.time("placed_at")
    if placed_at is None and not row.raw("placed_at"):
        row.fail("placed_at", "required")
    bet_type = row.choice("bet_type", _BET_TYPES)
    sportsbook = row.text("sportsbook", _TEXT_LENGTH["sportsbook"])
    notes = row.text("notes", _TEXT_LENGTH["notes"])
    odds_source = row.choice("odds_source", ("legs", "override"))
    odds = row.price("odds_decimal", settled)
    if odds is None and not row.raw("odds_decimal"):
        row.fail("odds_decimal", "required")
    stake = row.number("stake", _MONEY)
    if stake is None and not row.raw("stake"):
        row.fail("stake", "required")
    elif stake is not None and (stake < 0 or (not settled and stake < MIN_STORED_STAKE)):
        row.fail("stake", "out_of_range")
        stake = None
    result = row.choice("result", sorted(BET_RESULTS), required=settled)
    payout = row.number("payout", _MONEY)
    if payout is not None and (payout < 0 or payout > MAX_STORED_MONEY):
        row.fail("payout", "out_of_range")
    profit = row.number("profit", _MONEY)
    settled_at = row.time("settled_at")
    if status == "pending":
        for column in ("result", "payout", "profit", "settled_at"):
            if row.raw(column):
                row.fail(column, "not_settled")
    legs = _legs(row, settled)
    tags: list[tuple[str, str]] = []
    seen: set[str] = set()
    for column in TAG_COLUMNS:
        value = unescape(row.raw(column))
        if not value:
            continue
        try:
            name, name_key = clean_name(value)
        except ApiError as exc:
            row.fail(column, "invalid_tag_name", exc.message)
            continue
        if name_key in seen:
            row.fail(column, "duplicate_tag")
            continue
        seen.add(name_key)
        tags.append((name, name_key))
    if row.failed or legs is None or stake is None or odds is None or placed_at is None:
        return None
    price_record = None
    if odds_source == "legs":
        try:
            priced, price_record = bets_service.price_from_legs(legs, record)
        except (ApiError, QuantError, ArithmeticError):
            row.fail("odds_decimal", "price_mismatch")
            return None
        if priced != odds:
            row.fail("odds_decimal", "price_mismatch")
            return None
    if not settled:
        try:
            check_payout_fits(stake, odds)
        except ApiError:
            row.fail("stake", "out_of_range")
            return None
    stored_payout: Decimal | None = None
    stored_profit: Decimal | None = None
    settle_record = None
    if settled and payout is not None:
        outputs, settle_record = record.run(
            "tracker.imported_settlement",
            "settlement",
            {"stake": str(stake), "payout": str(payout), "result": result},
        )
        stored_payout, stored_profit = Decimal(outputs["payout"]), Decimal(outputs["profit"])
        if profit is not None and profit != stored_profit:
            row.fail("profit", "profit_mismatch")
            return None
    elif profit is not None:
        row.fail("profit", "profit_mismatch")
        return None
    bet = Bet(
        user_id=user_id,
        bet_type=bet_type,
        status=status,
        result=result if settled else None,
        sport=_sport(legs),
        sportsbook=sportsbook or "",
        stake=stake,
        odds_decimal=odds,
        odds_source=odds_source,
        price_record=price_record,
        payout=stored_payout,
        profit=stored_profit,
        settle_record=settle_record,
        notes=notes,
        placed_at=placed_at,
        settled_at=settled_at if settled else None,
        settled_by=None,
        source="manual",
        external_provider=RESERVED_KEY,
        external_bet_id=key,
        legs=legs,
    )
    return Parsed(key, bet, tags)


def _header_problems(header: Sequence[str]) -> list[Problem]:
    problems: list[Problem] = []
    known = set(HEADER)
    seen: set[str] = set()
    for name in header:
        if name not in known:
            problems.append(Problem(1, name, "unknown_column"))
        elif name in seen:
            problems.append(Problem(1, name, "repeated_column"))
        seen.add(name)
    for name in BET_COLUMNS:
        if name not in seen:
            problems.append(Problem(1, name, "missing_column"))
    tags = [n for n in range(1, MAX_TAGS_PER_BET + 1) if f"tag_{n}" in seen]
    if tags != list(range(1, len(tags) + 1)):
        problems.append(Problem(1, f"tag_{tags[-1]}", "columns_out_of_order"))
    groups = [
        n for n in range(1, MAX_LEGS + 1) if any(f"leg{n}_{name}" in seen for name in LEG_FIELDS)
    ]
    if not groups:
        problems.append(Problem(1, "leg1_odds_decimal", "missing_column"))
    elif groups != list(range(1, len(groups) + 1)):
        problems.append(Problem(1, f"leg{groups[-1]}_odds_decimal", "columns_out_of_order"))
    for n in groups:
        for name in LEG_FIELDS:
            if f"leg{n}_{name}" not in seen:
                problems.append(Problem(1, f"leg{n}_{name}", "missing_column"))
    return problems


@dataclass(frozen=True, slots=True)
class ImportTally:
    rows: int
    imported: int
    duplicates: int
    tags_created: int
    tags_linked: int
    tags_linked_to_duplicates: int
    #: Tags from the file not added to a bet already in the account that carries
    #: ``MAX_TAGS_PER_BET`` (a new bet's row holds at most that many, so it takes them all).
    tags_skipped_full: int


def _refuse(problems: list[Problem]) -> ApiError:
    shown = [problem.out() for problem in problems[:MAX_PROBLEMS]]
    count = len(problems)
    message = copy.CSV_INVALID_ONE if count == 1 else copy.CSV_INVALID_MANY.format(count=count)
    return ApiError(
        422,
        "csv_invalid",
        message,
        details={"problems": shown, "more": max(0, count - MAX_PROBLEMS)},
    )


def _records(text: str) -> Iterator[list[str]]:
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    for record in reader:
        if record:
            yield record


def import_rows(
    db: Session,
    user_id: str,
    text: str,
    first_row: int,
    record: Recorder,
    access: Access,
    max_bets: int,
    now: datetime,
) -> ImportTally:
    """Import one part of a file: all or nothing. Every row is checked before anything is
    written; any problem answers 422 ``csv_invalid`` listing them by the file's rows."""
    if text.startswith(BOM):
        text = text[len(BOM) :]
    try:
        records = list(_records(text))
    except csv.Error:
        raise _refuse([Problem(first_row - 1, "", "not_csv")]) from None
    if not records:
        raise _refuse([Problem(1, "", "no_header")])
    header, data = records[0], records[1:]
    problems = _header_problems(header)
    if problems:
        raise _refuse(problems)
    if len(data) > MAX_IMPORT_ROWS:
        raise _refuse([Problem(first_row + MAX_IMPORT_ROWS, "", "too_many_rows")])
    parsed: list[Parsed] = []
    seen_keys: set[str] = set()
    for index, cells in enumerate(data):
        row_number = first_row + index
        if len(cells) != len(header):
            problems.append(Problem(row_number, "", "wrong_cell_count"))
            continue
        row = _Row(dict(zip(header, cells, strict=True)), row_number, problems)
        key = row.key()
        if key and key in seen_keys:
            row.fail("bet_id", "repeated_id")
        seen_keys.add(key)
        result = _row_to_bet(row, user_id, record)
        if result is not None and not row.failed:
            parsed.append(result)
    if problems:
        raise _refuse(problems)
    return _write_rows(db, user_id, parsed, access, max_bets, now)


def _existing(db: Session, user_id: str, keys: Sequence[str]) -> dict[str, str]:
    """File id -> the account's bet id, for rows already in the account."""
    found: dict[str, str] = {}
    for start in range(0, len(keys), 500):
        part = keys[start : start + 500]
        for bet_id, provider, external in db.execute(
            select(Bet.id, Bet.external_provider, Bet.external_bet_id).where(
                Bet.user_id == user_id,
                or_(
                    Bet.id.in_(part),
                    and_(Bet.external_provider == RESERVED_KEY, Bet.external_bet_id.in_(part)),
                ),
            )
        ):
            if provider == RESERVED_KEY and external in part:
                found[external] = bet_id
            if bet_id in part:
                found.setdefault(bet_id, bet_id)
    return found


def _write_rows(
    db: Session,
    user_id: str,
    parsed: list[Parsed],
    access: Access,
    max_bets: int,
    now: datetime,
) -> ImportTally:
    lock_user(db, user_id)
    existing = _existing(db, user_id, [p.key for p in parsed])
    new = [p for p in parsed if p.key not in existing]
    count = int(db.scalar(select(func.count()).select_from(Bet).where(Bet.user_id == user_id)) or 0)
    if count + len(new) > max_bets:
        raise bets_service.bet_limit_reached(max_bets)
    tags = {
        tag.name_key: tag for tag in db.scalars(select(BetTag).where(BetTag.user_id == user_id))
    }
    wanted: dict[str, str] = {}
    for p in parsed:
        for name, key in p.tags:
            if key not in tags:
                wanted.setdefault(key, name)
    check_room(access, len(tags), len(wanted))
    for key, name in wanted.items():
        tag = BetTag(user_id=user_id, name=name, name_key=key, created_at=now)
        db.add(tag)
        tags[key] = tag
    for p in new:
        db.add(p.bet)
    db.flush()
    new_pairs = [(p.bet.id, tags[key].id) for p in new for _, key in p.tags]
    old_pairs = [
        (existing[p.key], tags[key].id) for p in parsed if p.key in existing for _, key in p.tags
    ]
    added_new = add_links(db, user_id, new_pairs, "import", now)
    added_old = add_links(db, user_id, old_pairs, "import", now)
    linked_new, linked_old = added_new.linked, added_old.linked
    return ImportTally(
        rows=len(parsed),
        imported=len(new),
        duplicates=len(parsed) - len(new),
        tags_created=len(wanted),
        tags_linked=linked_new + linked_old,
        tags_linked_to_duplicates=linked_old,
        tags_skipped_full=added_new.skipped_full + added_old.skipped_full,
    )
