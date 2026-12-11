"""Which sportsbooks and teams a user's bets name (F14). Lookups and tallies, no arithmetic.

**Teams** are found by F01's matcher only (:meth:`checkbet.parser.Lexicon.team_hits`), so
Check My Bet and onboarding cannot disagree on what a team match is: full name, city,
nickname, or an abbreviation written in capitals; word boundaries; at one position the
longest alias wins; an alias of more than one team matches nothing.

**Books** are matched by one rule for both sources: a bet's sportsbook text, folded as F01
folds a slip line, equals the folded key or the folded name of exactly one of the data
provider's sportsbooks.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from ..checkbet.parser import Lexicon, TeamHit, fold_key, fold_with_map
from ..providers import SportsDataProvider

#: Where a leg text came from, in the order "first seen" reads them.
SELECTION = 0
GAME = 1


@dataclass(frozen=True, slots=True)
class Sample:
    """One bet (or the one slip), newest first by ``index``."""

    index: int
    placed_at: datetime | None
    #: The stake as a two-decimal string, or ``None`` when the bet or slip has none.
    stake: str | None
    sportsbook_text: str | None


@dataclass(slots=True)
class _TeamSeen:
    samples: set[int] = field(default_factory=set)
    selection: bool = False
    first: tuple[int, int, int, int] = (0, 0, 0, 0)


@dataclass(frozen=True, slots=True)
class TeamCount:
    team_id: str
    bets: int


@dataclass(frozen=True, slots=True)
class TeamsFound:
    listed: list[TeamCount]
    already_watched: int
    more: int


class Teams:
    """The teams named by leg texts, added one text at a time; only the hits are kept."""

    def __init__(self, lexicon: Lexicon) -> None:
        self.lexicon = lexicon
        self._seen: dict[str, _TeamSeen] = {}

    def add_text(self, sample: int, position: int, source: int, text: str | None) -> None:
        if text:
            self.add_hits(sample, position, source, self.lexicon.team_hits(fold_with_map(text)))

    def add_hits(self, sample: int, position: int, source: int, hits: Iterable[TeamHit]) -> None:
        for hit in hits:
            if len(hit.team_ids) != 1:
                continue  # an alias of several teams names none of them (F01's rule)
            (team_id,) = hit.team_ids
            key = (sample, position, source, hit.start)
            seen = self._seen.get(team_id)
            if seen is None:
                seen = self._seen[team_id] = _TeamSeen(first=key)
            elif key < seen.first:
                seen.first = key
            seen.samples.add(sample)
            if source == SELECTION:
                seen.selection = True

    def ranked(self, watched: set[str], limit: int) -> TeamsFound:
        """Selection teams before teams named only in a game label; then more bets first;
        then the order first seen (newest bet first, legs by position, selection before
        game label, left to right). Teams already watched are counted, not listed."""
        order = sorted(
            self._seen.items(),
            key=lambda item: (not item[1].selection, -len(item[1].samples), item[1].first),
        )
        fresh = [TeamCount(team_id, len(seen.samples)) for team_id, seen in order]
        listed = [t for t in fresh if t.team_id not in watched]
        return TeamsFound(
            listed=listed[:limit],
            already_watched=len(fresh) - len(listed),
            more=max(len(listed) - limit, 0),
        )


@dataclass(frozen=True, slots=True)
class BookCount:
    key: str
    name: str
    bets: int


@dataclass(slots=True)
class _Miss:
    name: str
    first: int
    bets: int = 0


@dataclass(frozen=True, slots=True)
class BooksFound:
    listed: list[BookCount]
    already_held: int
    more: int
    unmatched: list[tuple[str, int]]


def book_index(provider: SportsDataProvider) -> dict[str, set[str]]:
    """Folded key and folded name -> the keys they could mean."""
    index: dict[str, set[str]] = {}
    for book in provider.list_sportsbooks():
        for text in (book.key, book.name):
            folded = fold_key(text)
            if folded:
                index.setdefault(folded, set()).add(book.key)
    return index


def books(
    samples: Sequence[Sample],
    provider: SportsDataProvider,
    held: Sequence[str],
    room: int,
    unmatched_limit: int,
) -> BooksFound:
    """The provider sportsbooks the samples name, ranked by number of samples, then the
    provider's order; at most ``room`` listed, the books already held counted instead.
    Names that match no sportsbook (or more than one) are listed in ``unmatched``: the
    first spelling seen, with how many samples name it, most first."""
    index = book_index(provider)
    order = {book.key: (n, book.name) for n, book in enumerate(provider.list_sportsbooks())}
    counts: dict[str, int] = {}
    unmatched: dict[str, _Miss] = {}
    for sample in samples:
        text = (sample.sportsbook_text or "").strip()
        if not text:
            continue
        folded = fold_key(text)
        keys = index.get(folded, set())
        if len(keys) == 1:
            (key,) = keys
            counts[key] = counts.get(key, 0) + 1
        else:
            miss = unmatched.setdefault(folded, _Miss(text, sample.index))
            miss.bets += 1
    held_set = set(held)
    fresh = sorted(
        (key for key in counts if key not in held_set),
        key=lambda key: (-counts[key], order[key][0]),
    )
    room = max(room, 0)
    misses = sorted(unmatched.values(), key=lambda m: (-m.bets, m.first))
    return BooksFound(
        listed=[BookCount(key, order[key][1], counts[key]) for key in fresh[:room]],
        already_held=len([key for key in counts if key in held_set]),
        more=max(len(fresh) - room, 0),
        unmatched=[(m.name, m.bets) for m in misses[:unmatched_limit]],
    )
