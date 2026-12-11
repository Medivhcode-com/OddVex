"""Finding teams and players named in a piece of text. Shared by the assistant and F13.

The bodies were moved here from ``assistant/engine.py``. With their default arguments the
helpers behave exactly as the assistant's old private methods did
(``tests/test_search_entities_parity.py`` compares them with a verbatim copy of the old
code). F13's market search passes its own ``key``, ``surname`` and ``contains``.

A leaf module: it imports only ``re`` and the provider record types.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import NamedTuple

from ..providers.base import Player, Team

#: Market words the assistant reads in a player question, and the prop key each means.
MARKET_WORDS: tuple[tuple[str, str], ...] = (
    ("passing yards", "passing_yards"),
    ("pass yards", "passing_yards"),
    ("rushing yards", "rushing_yards"),
    ("rush yards", "rushing_yards"),
    ("receptions", "receptions"),
    ("catches", "receptions"),
    ("rebounds", "rebounds"),
    ("boards", "rebounds"),
    ("assists", "assists"),
    ("threes", "threes"),
    ("three-pointers", "threes"),
    ("3-pointers", "threes"),
    ("strikeouts", "strikeouts"),
    ("shots", "shots"),
    ("hits", "hits"),
    ("points", "points"),
)

#: A team abbreviation as the assistant reads it: three capital letters as one word.
ABBREVIATION = re.compile(r"\b[A-Z]{3}\b")

_WORD_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")


def word_spans(needle: str, haystack: str) -> list[tuple[int, int]]:
    """Every occurrence of ``needle`` in ``haystack`` (overlapping ones included) whose
    neighbours are not ``[a-z0-9]``: the boundary of the old
    ``(?<![a-z0-9])needle(?![a-z0-9])`` regex, found with ``str.find`` (a regex per name
    is far slower over a large catalogue)."""
    if not needle:
        # No provider name is empty; the regex answer is kept for exact parity.
        return [
            (match.start(), match.end())
            for match in re.finditer(r"(?<![a-z0-9])(?![a-z0-9])", haystack)
        ]
    spans: list[tuple[int, int]] = []
    start = haystack.find(needle)
    while start != -1:
        end = start + len(needle)
        before_ok = start == 0 or haystack[start - 1] not in _WORD_CHARACTERS
        after_ok = end == len(haystack) or haystack[end] not in _WORD_CHARACTERS
        if before_ok and after_ok:
            spans.append((start, end))
        start = haystack.find(needle, start + 1)
    return spans


def word_in(needle: str, haystack: str) -> bool:
    return bool(word_spans(needle, haystack))


def last_word(name_key: str) -> str:
    """The assistant's surname rule: the last whitespace-separated word."""
    return name_key.split()[-1]


class TeamHit(NamedTuple):
    team: Team
    #: ``name``, ``nickname``, ``city`` or ``abbreviation``.
    attribute: str
    #: The catalogue text that matched (the team's attribute value).
    alias: str


Contains = Callable[[str, str], bool]


def team_hits(
    teams: Sequence[Team],
    original: str,
    text: str,
    key: Callable[[str], str] = str.lower,
    contains: Contains = word_in,
) -> list[TeamHit]:
    """Every team match, in the order the assistant's ``_find_team`` tries them: by name,
    nickname and city (longest first within each, provider order on a tie), then by a
    three-capital abbreviation written in ``original``."""
    hits: list[TeamHit] = []
    for attribute in ("name", "nickname", "city"):
        candidates = sorted(teams, key=lambda t: -len(getattr(t, attribute)))
        for team in candidates:
            alias = getattr(team, attribute)
            if contains(key(alias), text):
                hits.append(TeamHit(team, attribute, alias))
    tokens = set(ABBREVIATION.findall(original))
    for team in teams:
        if team.abbreviation in tokens:
            hits.append(TeamHit(team, "abbreviation", team.abbreviation))
    return hits


def find_team(
    teams: Sequence[Team], original: str, text: str, key: Callable[[str], str] = str.lower
) -> Team | None:
    hits = team_hits(teams, original, text, key=key)
    return hits[0].team if hits else None


def find_players(
    players: Iterable[Player],
    text: str,
    key: Callable[[str], str] = str.lower,
    surname: Callable[[str], str] = last_word,
    contains: Contains = word_in,
) -> list[Player]:
    """The players whose full name is in ``text``; if none, those whose surname is."""
    players = list(players)
    full = [p for p in players if contains(key(p.name), text)]
    if full:
        return full
    return [p for p in players if contains(surname(key(p.name)), text)]
