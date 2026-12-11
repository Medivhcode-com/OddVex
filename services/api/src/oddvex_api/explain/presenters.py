"""Input rows of an explanation (F07): one presenter per P0.2 input name.

A presenter relabels the recorded value of one input as rows of text and writes every
recorded number verbatim, as the JSON text it was recorded with (``-121``, ``1.909091``,
``"50.00"`` as ``50.00``): it never rounds, converts or computes. A time is written as its
recorded text with ``T`` read as a space and ``Z`` as `` UTC``. A presenter reads at most
:data:`MAX_ROWS_PER_INPUT` items and reports how many it left out. Rows keep the recorded
order; a label never carries a number that is not recorded (no counters).

Every input name of every registered method needs a presenter here, and a place in
exactly one of :data:`MARKET_INPUTS` and :data:`OTHER_INPUTS` (tested, so an input added
by a later item fails closed until it has both). Standard library only.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

MAX_ROWS_PER_INPUT = 100

#: Inputs that hold current market data (book quotes, prop offers, line history): what
#: P0.6 withholds from a suppressed viewer, and where the source books are read from.
#: ``legs`` (F01's slip legs, F03's placement legs) and ``bets`` (F03's Leak Report week)
#: carry book quotes inside each item.
MARKET_INPUTS = frozenset({"quotes", "offers", "series", "legs", "bets"})
#: Every other input: the event, the clock, game logs, the user's own bets and the
#: numbers a calculator was sent.
OTHER_INPUTS = frozenset(
    {
        "event",
        "clock",
        "log",
        "recent_values",
        "bet",
        "pricing",
        "price",
        "settlement",
        "payout",
        "profit",
        "facts",
        "request",
        # F01 to F05: the user's books, the sportsbook catalog and the records pack's
        # own records (stored bets, imported statements, the tax year, the loss rules).
        "books",
        "book_ids",
        "sportsbooks",
        "wagers",
        "statements",
        "period",
        "rules",
        # F10: the game log with each game's overtime marker.
        "trend_log",
    }
)

Row = tuple[str, str]


def text(value: Any) -> str:
    """A recorded value as text, verbatim: a string as itself (a time made readable), a
    number as its JSON text, null as "none", a boolean as yes or no."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):
        return when(value)
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, list):
        return ", ".join(text(item) for item in value) if value else "none"
    return json.dumps(value, sort_keys=True)


def when(value: str) -> str:
    """A recorded ISO time as ``2026-03-14 19:29:58 UTC``; any other text unchanged."""
    if len(value) >= 20 and value[4] == "-" and value[10] == "T" and value.endswith("Z"):
        return value[:10] + " " + value[11:-1] + " UTC"
    return value


def _book(key: Any, names: Mapping[str, str]) -> str:
    return names.get(key, str(key)) if isinstance(key, str) else text(key)


def _cut(items: list[Any]) -> tuple[list[Any], int]:
    return items[:MAX_ROWS_PER_INPUT], max(0, len(items) - MAX_ROWS_PER_INPUT)


def _status(status: Any, updated: Any) -> str:
    return f"{text(status)}, updated {text(updated)}"


# ------------------------------------------------------------------ the market
def _quotes(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = []
    for book, status, updated, outcomes in items:
        prices = "; ".join(
            f"{text(key)} {text(price)}"
            if line is None
            else f"{text(key)} {text(line)} at {text(price)}"
            for key, line, price in outcomes
        )
        rows.append((_book(book, names), f"{_status(status, updated)}: {prices or 'no prices'}"))
    return rows, more


def _offers(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = [
        (
            _book(book, names),
            f"{_status(status, updated)}: line {text(line)}, "
            f"over {text(over)}, under {text(under)}",
        )
        for book, status, updated, line, over, under in items
    ]
    return rows, more


def _series(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = []
    for book, outcome, points in items:
        shown = "; ".join(
            f"{text(at)} {text(price)}"
            if line is None
            else f"{text(at)} {text(line)} at {text(price)}"
            for at, line, price in points
        )
        rows.append((f"{_book(book, names)}, {text(outcome)}", shown or "no points"))
    return rows, more


def _nested_quotes(item: Mapping[str, Any]) -> list[Any]:
    """The quotes inside one item of ``legs`` or ``bets`` (F01, F03): its own, and those
    of its ``placement`` and ``close`` reads."""
    found = list(item.get("quotes") or [])
    for moment in ("placement", "close"):
        read = item.get(moment)
        if isinstance(read, Mapping):
            found += list(read.get("quotes") or [])
    return found


def _books_of(name: str, value: Any) -> list[str]:
    """The book keys in a market input, in first-seen order."""
    if not isinstance(value, list):
        return []
    keys: list[Any] = []
    for item in value:
        if isinstance(item, list) and item:
            keys.append(item[0])
        elif isinstance(item, Mapping):
            keys += [
                quote[0] for quote in _nested_quotes(item) if isinstance(quote, list) and quote
            ]
    return [key for key in keys if isinstance(key, str)]


# --------------------------------------------------------------- other inputs
_CLOCK_LABELS = {
    "now": "Time of the calculation",
    "threshold_status": "Game status used for the stale rule",
    "stale_after_seconds": "A quote older than this many seconds is stale",
    "score_updated_at": "Score last updated",
}

_BET_LABELS = {
    "stake": "Stake",
    "price": "Price (decimal odds)",
    "price_source": "Price taken from",
    "status": "Status",
    "result": "Result",
    "cashout_amount": "Cash-out amount",
    "payout": "Amount returned",
}

_REQUEST_LABELS = {
    "odds": "Odds entered",
    "odds_format": "Odds format",
    "labels": "Labels",
    "win_probability": "Win probability entered",
    "stake": "Stake",
    "closing_odds": "Closing odds entered",
    "closing_opposite_odds": "Closing odds of the other side",
    "legs": "Legs",
    "label": "Label",
    "event_id": "Game",
    "result": "Result",
}


def _keyed(value: Any, labels: Mapping[str, str]) -> list[Row]:
    return [
        (labels.get(key, key.replace("_", " ").capitalize()), text(item))
        for key, item in value.items()
    ]


def _clock(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    return _keyed(value, _CLOCK_LABELS), 0


def _event(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    score = value.get("score")
    shown = "none" if score is None else f"home {text(score[0])}, away {text(score[1])}"
    return [("Status", text(value.get("status"))), ("Score", shown)], 0


def _log(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = [
        (text(event_id), f"{'home' if is_home else 'away'} against {text(opponent)}: {text(stat)}")
        for event_id, is_home, opponent, stat in items
    ]
    return rows, more


def _overtime(marker: Any) -> str:
    """A recorded overtime marker: None is "not reported", never "no"."""
    return "not reported" if marker is None else text(marker)


def _trend_log(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    """F10: :func:`_log`'s rows with each game's overtime marker as recorded."""
    items, more = _cut(list(value))
    rows = [
        (
            text(event_id),
            f"{'home' if is_home else 'away'} against {text(opponent)}: {text(stat)}; "
            f"past regulation: {_overtime(overtime)}",
        )
        for event_id, is_home, opponent, stat, overtime in items
    ]
    return rows, more


def _recent(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    return [("Game, most recent first", text(item)) for item in items], more


def _leg_text(leg: list[Any]) -> str:
    _, price, closing, line, result = leg
    return (
        f"price {text(price)}, closing price {text(closing)}, "
        f"line {text(line)}, result {text(result)}"
    )


def _bet(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    rows = [(_BET_LABELS.get(k, k), text(v)) for k, v in value.items() if k != "legs"]
    legs, more = _cut(list(value.get("legs") or []))
    rows += [(f"Leg position {text(leg[0])}", _leg_text(leg)) for leg in legs]
    return rows, more


def _pricing(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    legs, more = _cut(list(value.get("legs") or []))
    return [("Leg price (decimal odds)", text(p)) for p in legs], more


def _scalar(label: str) -> Callable[[Any, Mapping[str, str]], tuple[list[Row], int]]:
    def rows(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
        return [(label, text(value))], 0

    return rows


def _settlement(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    rows = [(_BET_LABELS.get(k, k), text(v)) for k, v in value.items() if k != "legs"]
    legs, more = _cut(list(value.get("legs") or []))
    rows += [("Leg", f"price {text(price)}, result {text(result)}") for price, result in legs]
    return rows, more


def _facts(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = []
    for fact in items:
        (
            _,
            status,
            result,
            sport,
            book,
            bet_type,
            stake,
            profit,
            price,
            placed,
            settled,
            market,
            clv,
        ) = fact
        rows.append(
            (
                f"Placed {text(placed)}",
                f"{text(sport)}, {text(book)}, {text(market)}, {text(bet_type)}, {text(status)}, "
                f"result {text(result)}, settled {text(settled)}: stake {text(stake)}, "
                f"profit {text(profit)}, price {text(price)}, CLV {text(clv)}",
            )
        )
    return rows, more


def _request(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    rows = [(_REQUEST_LABELS.get(k, k), text(v)) for k, v in value.items() if k != "legs"]
    legs, more = _cut(list(value.get("legs") or []))
    for leg in legs:
        rows.append(
            (
                "Leg",
                ", ".join(f"{_REQUEST_LABELS.get(k, k).lower()} {text(v)}" for k, v in leg.items()),
            )
        )
    return rows, more


# ------------------------------------------------------- F01 to F05's inputs
def _item_text(item: Any) -> str:
    """One recorded item written verbatim: an object as its members, anything else as
    :func:`text`."""
    if isinstance(item, Mapping):
        return "; ".join(f"{key.replace('_', ' ')} {text(value)}" for key, value in item.items())
    return text(item)


def _items(label: str) -> Callable[[Any, Mapping[str, str]], tuple[list[Row], int]]:
    """One row per recorded item, in recorded order."""

    def rows(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
        items, more = _cut(list(value))
        return [(label, _item_text(item)) for item in items], more

    return rows


def _book_list(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    return [("Sportsbook", _book(key, names)) for key in items], more


def _sportsbooks(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    return [(text(book_id), _book(key, names)) for book_id, key in items], more


def _wagers(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = [
        (text(name), f"profit {text(profit)}, {text(dated_by)} {text(when)}")
        for _key, name, profit, when, dated_by in items
    ]
    return rows, more


def _statements(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    items, more = _cut(list(value))
    rows = [
        (
            f"Statement {text(statement_id)}",
            f"{text(start)} to {text(end)}, books {text([name for name, _ in books])}, "
            f"lines {text(lines)}",
        )
        for statement_id, start, end, books, lines in items
    ]
    return rows, more


_PERIOD_LABELS = {"tax_year": "Tax year", "time_zone": "Time zone"}


def _period(value: Any, names: Mapping[str, str]) -> tuple[list[Row], int]:
    return _keyed(value, _PERIOD_LABELS), 0


@dataclass(frozen=True, slots=True)
class Presenter:
    label: str
    rows: Callable[[Any, Mapping[str, str]], tuple[list[Row], int]]


INPUTS: dict[str, Presenter] = {
    "quotes": Presenter("Each book's quote (American odds)", _quotes),
    "offers": Presenter("Each book's prop offer (American odds)", _offers),
    "series": Presenter("Recorded prices of each book and outcome (American odds)", _series),
    "clock": Presenter("Clock and stale rule", _clock),
    "event": Presenter("The game", _event),
    "log": Presenter("The player's games (stat value per game)", _log),
    "recent_values": Presenter("The player's last listed games (stat value)", _recent),
    "bet": Presenter("Your bet as entered", _bet),
    "pricing": Presenter("Leg prices used for the bet's price", _pricing),
    "price": Presenter("The bet's price", _scalar("Price (decimal odds)")),
    "settlement": Presenter("What the settlement was given", _settlement),
    "payout": Presenter("Stored amount returned", _scalar("Amount returned")),
    "profit": Presenter("Stored profit", _scalar("Profit")),
    "facts": Presenter("Your bets used (one line per bet)", _facts),
    "request": Presenter("What you entered in the calculator", _request),
    # F01 to F05.
    "books": Presenter("Your sportsbooks", _book_list),
    "legs": Presenter("Each leg and the quotes it was priced from (American odds)", _items("Leg")),
    "book_ids": Presenter("Your sportsbooks (provider ids)", _book_list),
    "sportsbooks": Presenter("Sportsbooks (provider id and key)", _sportsbooks),
    "bets": Presenter(
        "Your bets of the week and the archived quotes they were compared with", _items("Bet")
    ),
    "wagers": Presenter("Your settled bets used (one line per bet)", _wagers),
    "statements": Presenter("Your imported statements", _statements),
    "period": Presenter("The tax year and time zone", _period),
    "rules": Presenter("The federal loss rules on file", _items("Rule")),
    # F10.
    "trend_log": Presenter(
        "The player's games (stat value per game, and whether it went past regulation)",
        _trend_log,
    ),
}

#: Labels of the scalar arguments of a call (every keyword argument of a method's
#: function that is not a data input; tested).
ARG_LABELS: dict[str, str] = {
    "market": "Market",
    "line": "Line compared",
    "keys": "Outcomes of the market",
    "outcome": "Outcome",
    "window": "Games in the window",
    "split": "Games included",
    "opponent": "Next opponent",
    "clv_method": "Method of each bet's CLV",
    # F01 Check My Bet.
    "offered": "Price on the slip (American odds)",
    "outcome_key": "Outcome",
    "offered_total": "Parlay price on the slip (American odds)",
    "offered_rule": "Where the offered price was taken from",
    "stated_legs": "Legs the slip states",
    "parlay_stated": "The slip says it is a parlay",
    # F03 Leak Report.
    "max_bets": "Most bets a week's figures are worked out for",
    "max_gap_seconds": "Largest gap between archive captures, in seconds",
}


def rows_of(name: str, value: Any, names: Mapping[str, str]) -> tuple[str, list[Row], int]:
    """``(label, rows, more)`` of one recorded input. ``KeyError`` for an input without a
    presenter (unreachable: a test requires one for every registered input)."""
    presenter = INPUTS[name]
    rows, more = presenter.rows(value, names)
    return presenter.label, rows, more


def books_of(name: str, value: Any) -> list[str]:
    return _books_of(name, value) if name in MARKET_INPUTS else []
