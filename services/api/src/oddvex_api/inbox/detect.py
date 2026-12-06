"""The one producer of inbox exceptions (F02). Pure: no I/O, no clock.

``detect(snapshot)`` runs the three detectors in a fixed order and returns every open
exception, each with a deterministic id (its kind and 32 hex characters of a SHA-256 over
its key). The inbox list, every correction and every dismissal start from this output.

* **gap**: a run of days between two date ranges an account's imports covered, that no
  import covered. Days before the first range and after the last are never a gap, and no
  day up to ``unchecked_until`` (an import that recorded no dates could have covered it).
* **duplicate**: a synced bet and a hand-entered bet with the same book (ignoring case),
  stake, price, leg count and leg markets, placed at most 48 hours apart, whose legs pair
  up one to one so that no pair differs in league, event (event id, or else event label,
  folded), line or outcome where both legs have one (:func:`legs_agree`). Matched one to
  one: each synced bet, oldest first, takes the nearest unmatched hand-entered bet among
  the ``MAX_DUPLICATE_PROBES`` nearest with its book, stake, price and markets. Selection
  text is not compared (the user sees both); the sentences say what was compared, never
  that the two are the same bet. Imported legs carry no event id and no outcome (the sync
  provider interface, ``sync.base.ExternalLeg``, has neither), so between an imported and
  a hand-entered bet only league, event label and line can differ: the other side of the
  same game or total, at the same book, stake, price and line, is listed (OQ-55).
* **grading**: a synced bet the source has settled, where OddVex is not settled, has
  another result, or (when the source sent an amount) another payout by more than $0.01.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import limits
from .keys import money_text, odds_text
from .snapshot import BetRow, ConnectionRow, LedgerSnapshot, LegKey, merge

KIND_ORDER = ("gap", "duplicate", "grading")

TITLES = {
    "gap": "Dates not imported",
    "duplicate": "Likely duplicate",
    "grading": "Grading disagreement",
}
#: What the user can do with each kind. A kind without a corrector is dismiss only.
ACTIONS: dict[str, tuple[str, ...]] = {
    "gap": ("dismiss",),
    "duplicate": ("correct", "dismiss"),
    "grading": ("correct", "dismiss"),
}
DISMISS_TEXTS = {
    "gap": "Mark these dates as checked",
    "duplicate": "These are different bets",
    "grading": "Keep my record as it is",
}
_RESULT_WORDS = {
    "won": "won",
    "lost": "lost",
    "push": "push",
    "void": "void",
    "half_won": "half won",
    "half_lost": "half lost",
    "cashout": "cashed out",
}


@dataclass(frozen=True, slots=True)
class InboxException:
    """One open exception. ``bet_ids`` are OddVex bets: for a duplicate the synced bet
    then the hand-entered one. ``source_bet_id`` is the bet whose stored source record is
    the source side (None when OddVex holds none)."""

    id: str
    kind: str
    connection_id: str | None
    bet_ids: tuple[str, ...]
    dates: tuple[date, date] | None
    source_bet_id: str | None
    source_summary: str
    oddvex_summary: str
    correction_text: str | None
    as_of: datetime | None = None


def exception_id(kind: str, key: str) -> str:
    return f"{kind}_{hashlib.sha256(key.encode()).hexdigest()[:32]}"


def result_word(result: str | None) -> str:
    return _RESULT_WORDS.get(result or "", result or "unknown")


def dollars(value: Decimal | None) -> str:
    return f"${money_text(value)}"


def _bets_word(count: int) -> str:
    return "1 bet" if count == 1 else f"{count} bets"


# ------------------------------------------------------------------------------ gap
def _sorted_connections(connections: tuple[ConnectionRow, ...]) -> list[ConnectionRow]:
    return sorted(
        connections, key=lambda c: (c.created_at.isoformat() if c.created_at else "", c.id)
    )


def _count_between(days: list[date], first: date, last: date) -> int:
    return bisect.bisect_right(days, last) - bisect.bisect_left(days, first)


def detect_gaps(snapshot: LedgerSnapshot) -> list[InboxException]:
    found: list[InboxException] = []
    # Placed dates, sorted once: each hole is counted with two bisections. Hand-entered
    # bets are counted only at the books the account's own imported bets are from.
    manual_days: dict[str, list[date]] = {}
    synced_days: dict[str, list[date]] = {}
    books: dict[str, set[str]] = {}
    for bet in snapshot.bets:
        if bet.source == "manual":
            manual_days.setdefault(bet.sportsbook_key, []).append(bet.placed_at.date())
        elif bet.source == "sync" and bet.connection_id is not None:
            synced_days.setdefault(bet.connection_id, []).append(bet.placed_at.date())
            books.setdefault(bet.connection_id, set()).add(bet.sportsbook_key)
    for days in itertools.chain(manual_days.values(), synced_days.values()):
        days.sort()
    for connection in _sorted_connections(snapshot.connections):
        merged = merge(connection.intervals)
        account_books = sorted(books.get(connection.id, ()))
        for before, after in itertools.pairwise(merged):
            first, last = before[1] + timedelta(days=1), after[0] - timedelta(days=1)
            if connection.unchecked_until is not None:
                first = max(first, connection.unchecked_until + timedelta(days=1))
            if first > last:
                continue
            synced = _count_between(synced_days.get(connection.id, []), first, last)
            manual = sum(
                _count_between(manual_days.get(book, []), first, last) for book in account_books
            )
            oddvex = (
                "OddVex holds no bets from this account placed on these dates."
                if not synced
                else f"OddVex holds {_bets_word(synced)} from this account placed on these dates."
            )
            if manual:
                where = (
                    "the sportsbook this account imports from"
                    if len(account_books) == 1
                    else "the sportsbooks this account imports from"
                )
                oddvex += f" You entered {_bets_word(manual)} by hand on these dates at {where}."
            key = f"gap|{connection.id}|{first.isoformat()}|{last.isoformat()}"
            found.append(
                InboxException(
                    id=exception_id("gap", key),
                    kind="gap",
                    connection_id=connection.id,
                    bet_ids=(),
                    dates=(first, last),
                    source_bet_id=None,
                    source_summary="No import from this account covered these dates.",
                    oddvex_summary=oddvex,
                    correction_text=None,
                )
            )
    return found


# ------------------------------------------------------------------------ duplicate
def _group(bet: BetRow) -> tuple[str, str, str, int]:
    return (bet.sportsbook_key, money_text(bet.stake), odds_text(bet.odds_decimal), bet.leg_count)


def _order(bet: BetRow) -> tuple[datetime, str]:
    return (bet.placed_at, bet.id)


def _leg_agrees(a: LegKey, b: LegKey) -> bool:
    """Two legs can be the same leg: the same market, and no league, event, line or
    outcome that both have and that differs. The event is compared by event id when both
    legs have one, else by event label when both have one. An imported leg has no event id
    and no outcome, so against one only league, event label and line are compared."""
    if a.market != b.market:
        return False
    if a.league and b.league and a.league != b.league:
        return False
    if a.event_id and b.event_id:
        if a.event_id != b.event_id:
            return False
    elif a.event and b.event and a.event != b.event:
        return False
    if a.line and b.line and a.line != b.line:
        return False
    return not (a.outcome and b.outcome and a.outcome != b.outcome)


def legs_agree(a: tuple[LegKey, ...], b: tuple[LegKey, ...]) -> bool:
    """True when the legs of two bets pair up one to one with every pair agreeing
    (:func:`_leg_agrees`). At most 20 legs a bet: augmenting paths, after a quick check of
    the two sorted lists side by side."""
    if len(a) != len(b):
        return False
    if all(_leg_agrees(x, y) for x, y in zip(a, b, strict=True)):
        return True
    partner = [-1] * len(b)  # leg of b -> the leg of a it is paired with

    def place(i: int, seen: set[int]) -> bool:
        for j, leg in enumerate(b):
            if j not in seen and _leg_agrees(a[i], leg):
                seen.add(j)
                if partner[j] < 0 or place(partner[j], seen):
                    partner[j] = i
                    return True
        return False

    return all(place(i, set()) for i in range(len(a)))


def _markets(legs: tuple[LegKey, ...]) -> tuple[str, ...]:
    return tuple(leg.market for leg in legs)  # sorted: ``market`` is the first field


def _by_distance(at: datetime, times: list[datetime]) -> Iterator[int]:
    """Indexes into ``times`` (sorted) within the window of ``at``, nearest first; equal
    distances go to the earlier time, and equal times in list order."""
    window = limits.DUPLICATE_WINDOW
    right = bisect.bisect_left(times, at)  # placed at or after ``at``
    left = right - 1  # placed before ``at``
    while True:
        to_left = at - times[left] if left >= 0 else None
        to_right = times[right] - at if right < len(times) else None
        if to_left is not None and to_left > window:
            to_left, left = None, -1
        if to_right is not None and to_right > window:
            to_right, right = None, len(times)
        if to_left is None and to_right is None:
            return
        if to_right is None or (to_left is not None and to_left <= to_right):
            start = left
            while start > 0 and times[start - 1] == times[left]:
                start -= 1
            yield from range(start, left + 1)
            left = start - 1
        else:
            yield right
            right += 1


def _match(
    snapshot: LedgerSnapshot, synced: list[BetRow], manual: list[BetRow]
) -> list[tuple[BetRow, BetRow, str]]:
    """Greedy one-to-one matching within one group: each synced bet, oldest first, looks
    at the unmatched hand-entered bets with its markets in ``(|time apart|, placed_at, id)``
    order, at most ``MAX_DUPLICATE_PROBES`` of them, and takes the first whose legs agree
    and whose pair is not dismissed.

    Hand-entered bets are kept per markets, sorted by ``(placed_at, id)``, and a matched
    one is taken out of its list, so a look is a bisection and at most the probe cap of
    leg comparisons, whatever the group holds.
    """
    lists: dict[tuple[str, ...], tuple[list[datetime], list[BetRow]]] = {}
    for m in sorted(manual, key=_order):
        legs = snapshot.legs.get(m.id)
        if legs is not None:
            times, rows = lists.setdefault(_markets(legs), ([], []))
            times.append(m.placed_at)
            rows.append(m)
    pairs: list[tuple[BetRow, BetRow, str]] = []
    for s in sorted(synced, key=_order):
        legs = snapshot.legs.get(s.id)
        found = lists.get(_markets(legs)) if legs is not None else None
        if legs is None or found is None:
            continue
        times, rows = found
        for _probe, index in zip(
            range(limits.MAX_DUPLICATE_PROBES), _by_distance(s.placed_at, times), strict=False
        ):
            m = rows[index]
            if not legs_agree(legs, snapshot.legs[m.id]):
                continue
            ident = exception_id("duplicate", f"duplicate|{s.id}|{m.id}")
            if ident in snapshot.dismissed:
                continue
            del times[index], rows[index]
            pairs.append((s, m, ident))
            break
    return pairs


def duplicate_summary() -> str:
    """What OddVex knows about a likely duplicate: what was compared, never that the two
    are one bet."""
    hours = int(limits.DUPLICATE_WINDOW.total_seconds()) // 3600
    return (
        "These look like the same bet: the imported one and one you entered by hand have "
        "the same book, stake, price and markets, no league or event that differs, and "
        f"were placed within {hours} hours of each other."
    )


def detect_duplicates(snapshot: LedgerSnapshot) -> list[InboxException]:
    groups: dict[tuple[str, str, str, int], tuple[list[BetRow], list[BetRow]]] = {}
    for bet in snapshot.bets:
        if bet.source in ("sync", "manual"):
            synced, manual = groups.setdefault(_group(bet), ([], []))
            (synced if bet.source == "sync" else manual).append(bet)
    pairs: list[tuple[BetRow, BetRow, str]] = []
    for synced, manual in groups.values():
        if not synced or not manual:
            continue
        pairs += _match(snapshot, synced, manual)
    found: list[InboxException] = []
    for s, m, ident in sorted(pairs, key=lambda pair: _order(pair[0])):
        record = snapshot.sources.get(s.id)
        found.append(
            InboxException(
                id=ident,
                kind="duplicate",
                connection_id=s.connection_id,
                bet_ids=(s.id, m.id),
                dates=None,
                source_bet_id=s.id if record is not None else None,
                source_summary=(
                    "The source sent the imported bet shown here."
                    if record is not None
                    else "OddVex holds no copy of what the source sent for this bet."
                ),
                oddvex_summary=duplicate_summary(),
                correction_text=(
                    "If they are the same bet, remove the one you entered by hand. The "
                    "imported bet stays. You can undo this."
                ),
                as_of=record.seen_at if record is not None else None,
            )
        )
    return found


# -------------------------------------------------------------------------- grading
def _payouts_differ(source: Decimal, oddvex: Decimal) -> bool:
    difference = Decimal(money_text(source)) - Decimal(money_text(oddvex))
    return abs(difference) > limits.PAYOUT_TOLERANCE


def detect_grading(snapshot: LedgerSnapshot) -> list[InboxException]:
    found: list[InboxException] = []
    for bet in sorted(snapshot.bets, key=_order):
        source = snapshot.sources.get(bet.id)
        if bet.source != "sync" or source is None or source.status != "settled":
            continue
        differs = (
            bet.status != "settled"
            or bet.result != source.result
            or (
                source.payout is not None
                and (bet.payout is None or _payouts_differ(source.payout, bet.payout))
            )
        )
        if not differs:
            continue
        key = "|".join(
            (
                "grading",
                bet.id,
                source.status,
                source.result or "",
                money_text(source.payout),
                bet.status,
                bet.result or "",
                money_text(bet.payout),
            )
        )
        said = result_word(source.result)
        if source.payout is not None:
            source_summary = (
                f"The source recorded this bet as {said}, payout {dollars(source.payout)}."
            )
            correction = (
                f"Record this bet as the source did: {said}, payout "
                f"{dollars(source.payout)}. You can undo this."
            )
        else:
            source_summary = f"The source recorded this bet as {said}, with no amount."
            correction = (
                f"Record this bet as the source did: {said}. OddVex works out the payout from "
                "the stake and price. You can undo this."
            )
        if bet.status != "settled":
            oddvex = "Your OddVex record has this bet as pending."
        elif bet.payout is None:
            oddvex = f"Your OddVex record says {result_word(bet.result)}, with no amount."
        else:
            oddvex = (
                f"Your OddVex record says {result_word(bet.result)}, payout {dollars(bet.payout)}."
            )
        found.append(
            InboxException(
                id=exception_id("grading", key),
                kind="grading",
                connection_id=bet.connection_id,
                bet_ids=(bet.id,),
                dates=None,
                source_bet_id=bet.id,
                source_summary=source_summary,
                oddvex_summary=oddvex,
                correction_text=correction,
                as_of=source.seen_at,
            )
        )
    return found


#: kind -> its detector. ``corrections.KINDS`` and ``schemas.InboxKind`` name the same
#: kinds (a test checks the three agree).
DETECTORS: dict[str, Callable[[LedgerSnapshot], list[InboxException]]] = {
    "gap": detect_gaps,
    "duplicate": detect_duplicates,
    "grading": detect_grading,
}


def detect(snapshot: LedgerSnapshot) -> list[InboxException]:
    """Every open exception: kinds in ``KIND_ORDER``, each in its detector's order, without
    the dismissed ones (a dismissed duplicate pair is left out before matching)."""
    found: list[InboxException] = []
    for kind in KIND_ORDER:
        found += DETECTORS[kind](snapshot)
    return [e for e in found if e.id not in snapshot.dismissed]
