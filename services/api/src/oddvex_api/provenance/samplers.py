"""Seeded input generators for the method digests (P0.2).

Every value is derived from ``rng.random()``, the one sequence Python keeps stable across
versions (a test rejects any other ``Random`` method here), so a Python upgrade cannot move
a digest. Prices come from small sets so that ties between books occur.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
_BOOKS = ("northline", "cardinal", "summit", "blueharbor", "kestrel", "oldmill")
_AMERICAN = (
    -250,
    -180,
    -150,
    -130,
    -120,
    -115,
    -110,
    -105,
    -100,
    100,
    105,
    110,
    120,
    135,
    150,
    210,
    300,
)


def whole(rng: random.Random, low: int, high: int) -> int:
    return low + int(rng.random() * (high - low + 1))


def pick(rng: random.Random, items: tuple[Any, ...] | list[Any]) -> Any:
    return items[int(rng.random() * len(items))]


def chance(rng: random.Random, p: float) -> bool:
    return rng.random() < p


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def time_before(rng: random.Random, max_seconds: int, future: int = 0) -> str:
    offset = rng.random() * (max_seconds + future) - future
    return iso(NOW - timedelta(seconds=offset))


def american(rng: random.Random) -> int:
    return int(pick(rng, _AMERICAN))


def decimal_text(rng: random.Random, low: float = 1.05, high: float = 6.0) -> str:
    return f"{low + rng.random() * (high - low):.6f}"


def money_text(rng: random.Random, high: float = 500.0) -> str:
    return f"{0.01 + rng.random() * high:.2f}"


def clock(rng: random.Random) -> dict[str, Any]:
    status = pick(rng, ("upcoming", "upcoming", "live", "final"))
    return {
        "now": iso(NOW),
        "threshold_status": status,
        "stale_after_seconds": 120 if status == "live" else 900,
        "score_updated_at": time_before(rng, 600)
        if status == "live" and chance(rng, 0.7)
        else None,
    }


def _outcomes(rng: random.Random, market: str, keys: tuple[str, ...]) -> list[list[Any]]:
    if market == "moneyline":
        return [[k, None, american(rng)] for k in keys]
    line = float(
        pick(rng, (-4.5, -3.5, -3.5, -3.0, 3.5) if market == "spread" else (210.5, 211.5, 211.5))
    )
    if market == "spread":
        return [[keys[0], line, american(rng)], [keys[1], -line, american(rng)]]
    return [[k, line, american(rng)] for k in keys]


def quotes(
    rng: random.Random, market: str = "moneyline", keys: tuple[str, ...] | None = None
) -> list[list[Any]]:
    if keys is None:
        keys = ("over", "under") if market == "total" else ("home", "away")
    found = []
    for book in _BOOKS[: whole(rng, 1, 6)]:
        status = pick(rng, ("open", "open", "open", "open", "suspended", "closed"))
        updated = None if chance(rng, 0.05) else time_before(rng, 1500, future=120)
        outcomes = _outcomes(rng, market, keys)
        if chance(rng, 0.05):
            outcomes = outcomes[:1]
        found.append([book, status, updated, outcomes])
    return found


def event(rng: random.Random) -> dict[str, Any]:
    status = pick(rng, ("upcoming", "live", "final"))
    score = [whole(rng, 0, 130), whole(rng, 0, 130)] if status != "upcoming" else None
    return {"status": status, "score": score}


def series(rng: random.Random) -> list[list[Any]]:
    found = []
    for book in _BOOKS[: whole(rng, 0, 3)]:
        for key in ("home", "away"):
            points = [
                [time_before(rng, 172800), pick(rng, (None, -3.5, 3.5)), american(rng)]
                for _ in range(whole(rng, 0, 4))
            ]
            found.append([book, key, points])
    return found


def offers(rng: random.Random) -> list[list[Any]]:
    found = []
    for book in _BOOKS[: whole(rng, 1, 6)]:
        status = pick(rng, ("open", "open", "open", "suspended", "closed"))
        line = None if chance(rng, 0.1) else float(pick(rng, (17.5, 18.5, 18.5, 19.5)))
        over = None if chance(rng, 0.05) else american(rng)
        under = None if chance(rng, 0.05) else american(rng)
        updated = None if chance(rng, 0.05) else time_before(rng, 1500, future=120)
        found.append([book, status, updated, line, over, under])
    return found


def game_log(rng: random.Random) -> list[list[Any]]:
    return [
        [
            f"evt_{i}",
            chance(rng, 0.5),
            pick(rng, ("team_a", "team_b", "team_c")),
            float(whole(rng, 0, 40)),
        ]
        for i in range(whole(rng, 0, 25))
    ]


def trend_log(rng: random.Random) -> list[list[Any]]:
    """:func:`game_log` rows with an overtime marker (F10). One draw per log decides whether
    one of its games is unreported (``None``, chance 0.3), so about 30% of the logs reach
    the "not reported" branch; every other game went past regulation with chance 1/4."""
    rows = game_log(rng)
    unknown = whole(rng, 0, len(rows) - 1) if chance(rng, 0.3) and rows else None
    marked = []
    for index, row in enumerate(rows):
        overtime = chance(rng, 0.25)
        marked.append([*row, None if index == unknown else overtime])
    return marked


_RESULTS = ("won", "lost", "push", "void", "half_won", "half_lost")


def bet(rng: random.Random) -> dict[str, Any]:
    legs = []
    for position in range(whole(rng, 1, 4)):
        closing = decimal_text(rng) if chance(rng, 0.6) else None
        line = f"{pick(rng, (-3.5, 2.5, 210.5)):.1f}" if chance(rng, 0.4) else None
        legs.append([position, decimal_text(rng), closing, line, pick(rng, (None, *_RESULTS))])
    status = pick(rng, ("pending", "settled"))
    return {
        "stake": money_text(rng),
        "price": decimal_text(rng, 1.05, 40.0),
        "price_source": pick(rng, ("legs", "override")),
        "status": status,
        "result": pick(rng, _RESULTS) if status == "settled" else None,
        "legs": legs,
    }


def facts(rng: random.Random) -> list[list[Any]]:
    found = []
    for index in range(whole(rng, 0, 30)):
        status = pick(rng, ("pending", "settled", "settled", "settled"))
        result = pick(rng, (*_RESULTS, "cashout")) if status == "settled" else None
        placed = NOW - timedelta(days=60 * rng.random())
        settled = placed + timedelta(hours=48 * rng.random()) if status == "settled" else None
        stake = money_text(rng, 200.0)
        profit = f"{(rng.random() - 0.5) * 400:.2f}" if status == "settled" else None
        found.append(
            [
                f"bet{index:04d}",
                status,
                result,
                pick(rng, ("nba", "nfl", "multi")),
                pick(rng, ("Kestrel Bets", "Northline")),
                pick(rng, ("straight", "parlay")),
                stake,
                profit,
                decimal_text(rng, 1.05, 12.0),
                iso(placed),
                iso(settled) if settled else None,
                pick(rng, ("moneyline", "spread", "multiple")),
                round(rng.random() * 0.2 - 0.1, 6) if chance(rng, 0.3) else None,
            ]
        )
    return found


def tag_lines(rng: random.Random) -> dict[str, Any]:
    """``tracker.tag_results`` inputs (F15): up to four tags and up to 90 settled lines, so
    that tags fall on both sides of the 30-bet threshold. Some lines carry no profit or a
    stake of 0.00; some lose every stake (no spread)."""
    tags = [f"tag{index:02d}" for index in range(whole(rng, 1, 4))]
    lines = []
    every_loss = chance(rng, 0.2)
    for index in range(whole(rng, 0, 90)):
        result = "lost" if every_loss else pick(rng, (*_RESULTS, "cashout", "won", "lost"))
        stake = "0.00" if chance(rng, 0.03) else money_text(rng, 200.0)
        if every_loss:
            profit: str | None = f"-{stake}"
        elif chance(rng, 0.05):
            profit = None
        else:
            profit = f"{(rng.random() - 0.5) * 400:.2f}"
        positions = [p for p in range(len(tags)) if chance(rng, 0.7)] or [0]
        lines.append(
            [
                f"bet{index:04d}",
                result,
                stake,
                profit,
                round(rng.random() * 0.2 - 0.1, 6) if chance(rng, 0.6) else None,
                positions,
            ]
        )
    return {"lines": lines, "tags": tags, "clv_method": "tracker.bet_clv@1"}


# ---------------------------------------------------------------- calculators
_FRACTIONS = ("1/2", "4/5", "10/11", "1/1", "6/5", "5/2", "3/1", "9/2")


def typed_price(rng: random.Random, odds_format: str) -> Any:
    """A price as a user types it in ``odds_format``."""
    if odds_format == "american":
        value = american(rng)
        return f"+{value}" if value > 0 and chance(rng, 0.5) else value
    if odds_format == "decimal":
        return round(1.05 + rng.random() * 8, 2)
    return pick(rng, _FRACTIONS)


def odds_format(rng: random.Random) -> str:
    return str(pick(rng, ("american", "american", "decimal", "fractional")))


def probability(rng: random.Random) -> float:
    return round(0.02 + rng.random() * 0.96, 4)


def convert_request(rng: random.Random) -> dict[str, Any]:
    chosen = odds_format(rng)
    return {"odds": typed_price(rng, chosen), "odds_format": chosen}


def no_vig_request(rng: random.Random) -> dict[str, Any]:
    chosen = odds_format(rng)
    count = whole(rng, 2, 4)
    labels = [f"Side {i + 1}" for i in range(whole(rng, 0, count))] or None
    return {
        "odds": [typed_price(rng, chosen) for _ in range(count)],
        "odds_format": chosen,
        "labels": labels,
    }


def ev_request(rng: random.Random) -> dict[str, Any]:
    chosen = odds_format(rng)
    return {
        "odds": typed_price(rng, chosen),
        "odds_format": chosen,
        "win_probability": probability(rng),
        "stake": round(0.01 + rng.random() * 999, 2),
    }


def parlay_request(rng: random.Random) -> dict[str, Any]:
    legs = []
    for index in range(whole(rng, 1, 5)):
        chosen = odds_format(rng)
        legs.append(
            {
                "odds": typed_price(rng, chosen),
                "odds_format": chosen,
                "label": f"Leg {index + 1} label" if chance(rng, 0.3) else None,
                "event_id": pick(rng, ("e1", "e2", "e3", None)),
                "win_probability": probability(rng) if chance(rng, 0.6) else None,
                "result": pick(rng, ("pending", "pending", "won", "push", "void")),
            }
        )
    stake = round(0.01 + rng.random() * 999, 2) if chance(rng, 0.7) else None
    return {"legs": legs, "stake": stake}


def clv_request(rng: random.Random) -> dict[str, Any]:
    chosen = odds_format(rng)
    return {
        "odds": typed_price(rng, chosen),
        "closing_odds": typed_price(rng, chosen),
        "closing_opposite_odds": typed_price(rng, chosen) if chance(rng, 0.5) else None,
        "odds_format": chosen,
    }


# ------------------------------------------------- F03: placement prices, leak report
_COVERAGE_REASONS = ("not_captured", "archive_gap", "archive_pruned")


def _leg_target(rng: random.Random) -> dict[str, Any]:
    market = str(pick(rng, ("moneyline", "spread", "total")))
    keys = ("over", "under") if market == "total" else ("home", "away")
    line = None
    if market == "spread":
        line = float(pick(rng, (-4.5, -3.5, -3.0, 3.5, 4.5)))
    elif market == "total":
        line = float(pick(rng, (210.5, 211.5)))
    return {"market": market, "outcome_key": pick(rng, keys), "line": line}


def _books(rng: random.Random) -> tuple[list[str], list[list[str]], str]:
    """The user's books as ids, the ``[id, key]`` pairs, and the id prefix: ids differ
    from keys in some draws, so a calculation that mixes them up moves the digest."""
    prefix = "sb_" if chance(rng, 0.3) else ""
    held = [prefix + b for b in _BOOKS if chance(rng, 0.4)]
    return held, [[prefix + b, b] for b in _BOOKS], prefix


def _read(rng: random.Random, market: str, prefix: str) -> dict[str, Any]:
    found = quotes(rng, market)
    for quote in found:
        quote[0] = prefix + quote[0]
    return {"quotes": found, "clock": clock(rng)}


def placement_legs(rng: random.Random) -> dict[str, Any]:
    """Inputs of ``archive.placement_prices``."""
    book_ids, sportsbooks, prefix = _books(rng)
    legs = []
    for _ in range(whole(rng, 1, 4)):
        target = _leg_target(rng)
        reason = pick(rng, ("leg_not_structured", *_COVERAGE_REASONS)) if chance(rng, 0.2) else None
        read = _read(rng, target["market"], prefix) if reason is None else None
        legs.append(
            {
                **target,
                "price": decimal_text(rng),
                "coverage_reason": reason,
                "quotes": None if read is None else read["quotes"],
                "clock": None if read is None else read["clock"],
            }
        )
    return {"legs": legs, "book_ids": book_ids, "sportsbooks": sportsbooks}


_CLOSE_REASONS = (
    "not_closed",
    "close_not_captured",
    "placed_after_close",
    "start_not_seen",
    "start_time_passed_upcoming",
    *_COVERAGE_REASONS,
)


def leak_bets(rng: random.Random) -> dict[str, Any]:
    """Inputs of ``leak.week``: up to 14 bets, so intervals (from 10 bets) occur."""
    book_ids, sportsbooks, prefix = _books(rng)
    bets = []
    for index in range(whole(rng, 0, 14)):
        bet_type = str(pick(rng, ("straight", "straight", "straight", "parlay", "sgp", "future")))
        settled = chance(rng, 0.6)
        result = pick(rng, (*_RESULTS, "cashout")) if settled else None
        profit = None
        if settled and not chance(rng, 0.1):
            profit = f"{(rng.random() - 0.5) * 200:.2f}"
        single = bet_type == "straight" and result != "void"
        target = _leg_target(rng) if single and chance(rng, 0.9) else None
        reads: dict[str, Any] = {}
        for moment, reasons in (("placement", _COVERAGE_REASONS), ("close", _CLOSE_REASONS)):
            if target is None:
                why = "void" if result == "void" else "not_a_single"
                if bet_type == "straight" and result != "void":
                    why = "leg_not_structured"
                reads[moment], reads[f"{moment}_reason"] = None, why
            elif chance(rng, 0.25):
                reads[moment], reads[f"{moment}_reason"] = None, pick(rng, reasons)
            else:
                reads[moment], reads[f"{moment}_reason"] = (
                    _read(rng, target["market"], prefix),
                    None,
                )
        bets.append(
            {
                "id": f"b{index}",
                "bet_type": bet_type,
                "status": "settled" if settled else "pending",
                "result": result,
                "stake": money_text(rng),
                "profit": profit,
                "price": decimal_text(rng),
                "placement_reason": reads["placement_reason"],
                "close_reason": reads["close_reason"],
                "leg": target,
                "placement": reads["placement"],
                "close": reads["close"],
            }
        )
    return {
        "bets": bets,
        "book_ids": book_ids,
        "sportsbooks": sportsbooks,
        "max_bets": int(pick(rng, (200, 200, 200, 5))),
        "max_gap_seconds": 840,
    }


# ------------------------------------------------------------- records (F05)
#: The zones a report can be asked in. Only these, and only dates from 2008 on, so that
#: system zone files and the ``tzdata`` package give the same local dates.
RECORD_ZONES = (
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Phoenix",
    "America/Los_Angeles",
    "America/Anchorage",
    "Pacific/Honolulu",
    "UTC",
)
_RECORD_BOOKS = (
    ("Fixture Book A", "fixture book a"),
    ("fixture book A", "fixture book a"),
    ("Fixture Book B", "fixture book b"),
    ("Fixture Book C", "fixture book c"),
)
_RECORD_START = datetime(2025, 12, 30, tzinfo=UTC)


def _cents_text(rng: random.Random, spread: float = 200.0) -> str:
    return f"{(rng.random() - 0.5) * spread:.2f}"


def _record_day(rng: random.Random, low: int, high: int) -> str:
    """A date of 2026 from day-of-year ``low`` to ``high`` (1-based), as ISO text."""
    return (datetime(2026, 1, 1) + timedelta(days=whole(rng, low, high) - 1)).date().isoformat()


def record_wagers(rng: random.Random) -> list[list[Any]]:
    lines = []
    for _ in range(whole(rng, 0, 30)):
        name, key = pick(rng, _RECORD_BOOKS)
        when = _RECORD_START + timedelta(seconds=int(rng.random() * 369 * 86_400))
        lines.append(
            [
                key,
                name,
                None if chance(rng, 0.05) else _cents_text(rng),
                iso(when),
                "placed" if chance(rng, 0.1) else "settled",
            ]
        )
    return lines


def record_statements(rng: random.Random) -> list[list[Any]]:
    """Up to two statements that never cover one sportsbook on one date twice."""
    found: list[list[Any]] = []
    cut = whole(rng, 30, 330)
    for index in range(whole(rng, 0, 2)):
        low, high = (whole(rng, 1, cut), cut) if index == 0 else (cut + 1, whole(rng, cut + 1, 365))
        books = [list(pick(rng, _RECORD_BOOKS[:3]))]
        if chance(rng, 0.3):
            books.append(list(_RECORD_BOOKS[3]))
        rows = []
        for _ in range(whole(rng, 0, 12)):
            book = whole(rng, 0, len(books) - 1)
            day = _record_day(rng, low, high)
            if chance(rng, 0.5):
                rows.append([book, day, _cents_text(rng), None, None])
            else:
                stake = f"{0.01 + rng.random() * 100:.2f}"
                payout = pick(rng, ("0.00", stake, f"{float(stake) * 1.9:.2f}"))
                rows.append([book, day, None, stake, payout])
        found.append(
            [f"st_{index}", _record_day(rng, low, low), _record_day(rng, high, high), books, rows]
        )
    return found


def record_period(rng: random.Random) -> dict[str, Any]:
    return {"tax_year": 2026, "time_zone": pick(rng, RECORD_ZONES)}


def record_clock(rng: random.Random) -> dict[str, Any]:
    return {
        "now": iso(
            datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=int(rng.random() * 375 * 86_400))
        )
    }


def record_rules(rng: random.Random) -> list[dict[str, Any]]:
    return [
        {
            "first_tax_year": pick(rng, (2025, 2026, 2027)),
            "last_tax_year": pick(rng, (None, 2026)),
            "loss_fraction": pick(rng, ("0.90", "0.80", "1.00")),
            "checked_on": "2026-12-03",
            "citation": "Sampled rule",
        }
    ]
