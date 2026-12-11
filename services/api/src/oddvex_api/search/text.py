"""Normal form for search text, surnames and whole-token matching.

The same :func:`normalise` is applied to the phrase, to every catalogue name and league
key, and to every vocabulary entry, so every comparison is between normalised strings.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from ..textnorm import fold

#: Catalogue names repeat on every request, so each is normalised once per process. The
#: memo is bounded; names that leave the catalogue age out.
MEMO_SIZE = 20_000

_APOSTROPHES = "'\u2019\u2018\u02bc`\u00b4\u2032"
#: A possessive 's at the end of a word of two or more letters ("tidewell's"). A one-letter
#: word keeps its s ("k's" reads "ks").
_POSSESSIVE = re.compile(rf"(?<=[^\W\d_]{{2}})[{_APOSTROPHES}]s(?![^\W_])")
_APOSTROPHE_TABLE = dict.fromkeys(map(ord, _APOSTROPHES), None)

#: The generational suffixes a surname ignores.
SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})


def normalise_phrase(value: str) -> str:
    """Folded (NFKC, casefold), possessive dropped, apostrophes removed, accents removed,
    every other non-alphanumeric character a space (except a ``.`` between two ASCII
    digits, so "25.5" stays), whitespace collapsed. Letters of other scripts stay.

    Not memoised: the user's phrase goes through this function, and nothing about a search
    is kept after the response. Catalogue names and vocabulary use :func:`normalise`."""
    text = fold(value)
    text = _POSSESSIVE.sub("", text)
    text = text.translate(_APOSTROPHE_TABLE)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    characters: list[str] = []
    last = len(text) - 1
    for index, character in enumerate(text):
        if character.isalnum() or (
            character == "."
            and 0 < index < last
            and text[index - 1] in "0123456789"
            and text[index + 1] in "0123456789"
        ):
            characters.append(character)
        else:
            characters.append(" ")
    return " ".join("".join(characters).split())


@lru_cache(maxsize=MEMO_SIZE)
def normalise(value: str) -> str:
    """:func:`normalise_phrase`, memoised, for catalogue names, league keys and vocabulary
    only (never the user's phrase). The memo is bounded at :data:`MEMO_SIZE` entries."""
    return normalise_phrase(value)


@lru_cache(maxsize=MEMO_SIZE)
def surname_key(name_key: str) -> str:
    """The last token of a normalised name, after dropping one trailing generational
    suffix (jr, sr, ii, iii, iv, v) unless that would leave nothing."""
    tokens = name_key.split()
    if len(tokens) > 1 and tokens[-1] in SUFFIXES:
        tokens = tokens[:-1]
    return tokens[-1] if tokens else ""


def token_spans(needle: str, text: str) -> list[tuple[int, int]]:
    """Every whole-token occurrence of ``needle`` in normalised ``text``: bounded by the
    start or end of the text or by a space. An empty needle never matches."""
    if not needle:
        return []
    spans: list[tuple[int, int]] = []
    start = text.find(needle)
    while start != -1:
        end = start + len(needle)
        if (start == 0 or text[start - 1] == " ") and (end == len(text) or text[end] == " "):
            spans.append((start, end))
        start = text.find(needle, start + 1)
    return spans


def token_in(needle: str, text: str) -> bool:
    return bool(token_spans(needle, text))
