"""Reading a bet slip (F01): a fixed grammar, one leg per line, no language model.

The parser is the only reader of slip text; text that came out of a screenshot reader is
handed to it like any other. It classifies every line as a leg, a slip field (stake,
sportsbook, parlay total) or an ignored line, and reads each leg's tokens: prices, spread
lines, totals, market words, team aliases and player names. It decides nothing about
markets: :mod:`.matcher` does, conservatively, from what is read here.

**No line that may be a leg is ignored.** A line is ignored only when it is clearly not a
leg: a header made only of :data:`HEADER_WORDS` (with at most one leg count, as in
``Parlay (2 legs)``), a payout line (``To win $80.12``, ``Cash out $9.50``) or a line with
no letter or digit at all. A parlay total is a line of :data:`PARLAY_TOTAL_WORDS` and one
price, nothing else. Every other line is a leg, so a line the grammar cannot read is
answered ``cannot price`` with a reason instead of being dropped, and the slip's combined
price and log draft then stop on it. A header's leg count and a parlay total are kept
(``stated_legs``, ``parlay_stated``) so that ``check.slip`` can refuse a slip whose legs
read do not add up to the slip it says it is.

Five rules keep an unreadable leg from looking like a readable one:

1. Before anything is read, every minus-like dash (U+2212, U+2012 to U+2015, U+FE63,
   U+FF0D) becomes ``-`` and U+FF0B becomes ``+``.
2. Every number pattern has the same guards: no letter, digit or point before it, and no
   digit, point or ``%`` after it. A digit left anywhere outside a read token or a team
   alias makes the leg ``unparsed``.
3. A moneyline needs an explicit word (``ml``, ``moneyline``, ``money line``) or a price;
   a line that names teams with neither is ``no_market``.
4. No word is skipped. Every word of a leg must be a read token, a team alias, a player
   name, a known market word (the draw word, an unsupported-market phrase, ``over`` or
   ``under``) or one of the few filler words of :data:`FILLER_WORDS`. Any other word is
   recorded in ``leftover_words``, and the matcher refuses the leg (``unparsed``) rather
   than read it as the main market: ``win to nil``, ``in overtime`` or a word the grammar
   has never seen are never priced as a moneyline. A draw word counts only once and on its
   own: written twice (``Draw/Draw``) or joined to a team or another word by ``/``
   (``United/Draw``), it is recorded (``draw_count``, ``draw_joined``) and the matcher
   refuses the leg.
5. No symbol is skipped either. A character that is neither a word character nor a space,
   outside every read token and name, must be one of :data:`ALLOWED_MARKS` (brackets, the
   ``/`` and ``@`` of a game, punctuation, a bullet); any other (``&``, ``+`` on its own,
   ``*``, ``=``, ``>``, ``%``, ``#``, a check mark) is recorded in ``leftover_marks`` and
   the leg is ``unparsed``.

Every pattern is a literal alternation or a fixed shape, with no nested quantifiers, so a
line of 200 characters is read in time linear in its length.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

#: Limits of one slip.
MAX_TEXT_CHARS = 4000
MAX_LINES = 40
MAX_LINE_CHARS = 200
MAX_LEGS = 20
MAX_SPORTSBOOK_CHARS = 80
#: The largest spread line read as a spread.
MAX_SPREAD = 60

_DASHES = str.maketrans(
    {
        "\u2212": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\ufe63": "-",
        "\uff0d": "-",
        "\uff0b": "+",
        "\u00bd": ".5",
    }
)
_GUARD_BEFORE = r"(?<![\w.])"
_GUARD_AFTER = r"(?![\d.%])"
_PRICE = re.compile(_GUARD_BEFORE + r"([+-])(\d{3,5})" + _GUARD_AFTER)
_SPREAD = re.compile(_GUARD_BEFORE + r"([+-])(\d{1,2}(?:\.[05])?)" + _GUARD_AFTER)
_TOTAL = re.compile(_GUARD_BEFORE + r"(over|under|o|u) ?(\d{1,3}(?:\.[05])?)" + _GUARD_AFTER)
_TOTAL_WORD = re.compile(r"(?<!\w)(?:over|under)(?!\w)")


def _words(*words: str) -> re.Pattern[str]:
    ordered = sorted(set(words), key=lambda w: (-len(w), w))
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in ordered) + r")(?!\w)")


#: ``EV`` is not read as an even price: bettors also write it for expected value.
_EVEN = _words("even", "evens")
_PICK = _words("pk", "pick", "pick'em", "pick\u2019em", "pickem", "pick em")
_MONEYLINE = _words("ml", "moneyline", "money line", "money-line")
_DRAW = _words("draw", "tie")
#: Markets F01 cannot price yet: periods, team totals, futures, specials, live bets and
#: player props. A phrase here gives ``market_not_supported`` wherever it stands outside a
#: team name, even when the rest of the line looks like a main market.
UNSUPPORTED_WORDS = (
    "1h",
    "2h",
    "first half",
    "second half",
    "1st half",
    "2nd half",
    "q1",
    "q2",
    "q3",
    "q4",
    "1q",
    "2q",
    "3q",
    "4q",
    "1st quarter",
    "2nd quarter",
    "3rd quarter",
    "4th quarter",
    "first quarter",
    "second quarter",
    "third quarter",
    "fourth quarter",
    "f5",
    "first 5",
    "first five",
    "first 5 innings",
    "1p",
    "2p",
    "3p",
    "first period",
    "1st period",
    "halftime",
    "team total",
    "tt",
    "future",
    "futures",
    "to win the",
    "championship",
    "title",
    "mvp",
    "season",
    "next goal",
    "race to",
    "anytime",
    "scorer",
    "to score",
    "points",
    "rebounds",
    "assists",
    "threes",
    "yards",
    "passing yards",
    "rushing yards",
    "receiving yards",
    "receptions",
    "touchdowns",
    "hits",
    "strikeouts",
    "shots",
    "saves",
    "home runs",
    "player",
    "prop",
    # Specials that read like a moneyline, a draw, a spread or a total (F01 round 1).
    "draw no bet",
    "dnb",
    "double chance",
    "or draw",
    "overtime",
    "in overtime",
    "ot",
    "regulation",
    "to nil",
    "win to nil",
    "clean sheet",
    "both halves",
    "both teams to score",
    "btts",
    "correct score",
    "exact score",
    "corner",
    "corners",
    "card",
    "cards",
    "booking",
    "bookings",
    "alt",
    "alternate",
    "live",
    "in play",
    "in-play",
)
_UNSUPPORTED = _words(*UNSUPPORTED_WORDS)
#: The only words of a leg that carry nothing and may be passed over (rule 4). Market words
#: (``ml``, ``pk``, ``even``, ``over``, ``under``, ``draw``) are read as tokens instead.
FILLER_WORDS = ("vs", "v", "versus", "at", "bet", "slip", "single", "straight")
_FILLER = _words(*FILLER_WORDS)
_WORD = re.compile(r"\w+")
#: The symbols a leg may hold outside its tokens and names (rule 5).
ALLOWED_MARKS = frozenset("()[]/@.,:;-'\u2019\"|\u2022\u00b7")
#: The words of a header line, the only lines without a price that are ignored. A header
#: may also hold one leg count (``2 legs``, ``3-leg``, ``2 picks``).
HEADER_WORDS = (
    "bet",
    "bets",
    "slip",
    "betslip",
    "parlay",
    "parlays",
    "sgp",
    "same",
    "game",
    "single",
    "singles",
    "straight",
    "my",
    "open",
    "placed",
    "accepted",
    "confirmed",
    "receipt",
    "ticket",
    "summary",
)
_HEADER_SET = frozenset(HEADER_WORDS)
#: Header words that say the slip is a parlay.
_PARLAY_HEADER = frozenset({"parlay", "parlays", "sgp"})
_LEG_COUNT = re.compile(r"(?<![\w.])(\d{1,2}) ?-? ?(?:legs?|picks?|selections?)(?!\w)")
#: The words a parlay total line may hold besides its one price; one of the first three
#: must be there.
PARLAY_TOTAL_WORDS = ("parlay", "odds", "sgp", "total", "combined", "price")
_PARLAY_TOTAL_SET = frozenset(PARLAY_TOTAL_WORDS)
_PARLAY_TOTAL_NEEDS = frozenset({"parlay", "odds", "sgp"})
#: Capitalised tokens that are never a team abbreviation.
RESERVED_TOKENS = frozenset(
    {"ML", "PK", "EV", "EVEN", "OT", "SGP", "TT", "O", "U", "Q1", "Q2", "Q3", "Q4", "F5", "1H"}
)

_STAKE = re.compile(
    r"^(?:stake|risk|wager|bet amount|amount)\s?:?\s?(?:usd\s?)?\$?"
    r"((?:\d{1,3}(?:,\d{3})+|\d{1,7})(?:\.\d{1,2})?)(?:\s?usd)?"
    r"(?:\s(?:to win|to pay|payout)\s?:?\s?\$?(?:\d{1,3}(?:,\d{3})+|\d{1,9})(?:\.\d{1,2})?)?$"
)
#: A payout line: its words and, at most, an amount of money. ``To win the title: ...`` is
#: not one (it is a leg).
_PAYOUT = re.compile(
    r"^(?:to win|to pay|to return|payout|total payout|potential payout|potential win"
    r"|potential return|returns|cash ?out)"
    r"(?:\s?:?\s?(?:usd\s?)?\$?(?:\d{1,3}(?:,\d{3})+|\d{1,9})(?:\.\d{1,2})?(?:\s?usd)?)?$"
)
_BOOK_PREFIX = re.compile(r"^(?:book|sportsbook)\s?:\s?(.*)$")
_DIGIT = re.compile(r"\d")


class SlipRefused(ValueError):
    """The slip as a whole cannot be read: ``code`` is the API error code."""

    def __init__(self, code: str, message: str, details: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def normalize(text: str) -> str:
    """NFKC with every minus-like dash read as ``-`` (rule 1)."""
    return unicodedata.normalize("NFKC", text.translate(_DASHES))


@dataclass(frozen=True)
class Folded:
    """A line folded for matching (caseless, whitespace collapsed), with each folded
    character's index in ``source``, the line after :func:`normalize`."""

    text: str
    index: tuple[int, ...]
    source: str

    def original(self, start: int, end: int) -> str:
        if start >= end:
            return ""
        return self.source[self.index[start] : self.index[end - 1] + 1]


def fold_with_map(text: str) -> Folded:
    source = normalize(text)
    chars: list[str] = []
    index: list[int] = []
    for position, char in enumerate(source):
        if char.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                index.append(position)
            continue
        for folded in unicodedata.normalize("NFKC", char.casefold()):
            chars.append(folded)
            index.append(position)
    while chars and chars[-1] == " ":
        chars.pop()
        index.pop()
    return Folded("".join(chars), tuple(index), source)


def fold_key(text: str) -> str:
    """The folded form :class:`Lexicon` keys are kept in (the same as a folded line)."""
    return fold_with_map(text).text


# ------------------------------------------------------------------ the lexicon
@dataclass(frozen=True)
class TeamName:
    id: str
    league: str
    name: str
    city: str | None
    nickname: str | None
    abbreviation: str | None


@dataclass(frozen=True)
class PlayerName:
    id: str
    name: str
    team_id: str


class Lexicon:
    """The names a slip line is matched against, built per request from the provider:
    team aliases (full name, city, nickname; an abbreviation only in capitals), player
    names (the full name, or the last name where only one player has it), sportsbooks
    and league keys. An alias of more than one team is kept, and matches nothing."""

    def __init__(
        self,
        teams: Iterable[TeamName],
        players: Iterable[PlayerName],
        sportsbooks: Iterable[tuple[str, str]],
        leagues: Iterable[str],
    ) -> None:
        league_keys = {key.upper() for key in leagues}
        self.aliases: dict[str, set[str]] = {}
        self.abbreviations: dict[str, set[str]] = {}
        self.teams: dict[str, TeamName] = {}
        for team in teams:
            self.teams[team.id] = team
            for alias in (team.name, team.city, team.nickname):
                if alias and fold_key(alias):
                    self.aliases.setdefault(fold_key(alias), set()).add(team.id)
            abbreviation = (team.abbreviation or "").strip()
            if (
                abbreviation
                and abbreviation.isalnum()
                and abbreviation.upper() == abbreviation
                and abbreviation not in league_keys
                and abbreviation not in RESERVED_TOKENS
            ):
                self.abbreviations.setdefault(abbreviation, set()).add(team.id)
        self.players: dict[str, PlayerName] = {}
        player_names: dict[str, set[str]] = {}
        last_names: dict[str, set[str]] = {}
        for player in players:
            self.players[player.id] = player
            full = fold_key(player.name)
            if full:
                player_names.setdefault(full, set()).add(player.id)
            parts = full.split(" ")
            if len(parts) > 1:
                last_names.setdefault(parts[-1], set()).add(player.id)
        for last, ids in last_names.items():
            if len(ids) == 1 and last not in player_names:
                player_names[last] = ids
        self.player_names = player_names
        self.sportsbooks: dict[str, str] = {}
        for key, name in sportsbooks:
            self.sportsbooks.setdefault(fold_key(key), key)
            self.sportsbooks.setdefault(fold_key(name), key)
        self._alias_re = _words(*self.aliases) if self.aliases else None
        self._abbr_re = (
            _words(*(fold_key(a) for a in self.abbreviations)) if self.abbreviations else None
        )
        self._player_re = _words(*self.player_names) if self.player_names else None

    def team_hits(self, line: Folded) -> list[TeamHit]:
        hits: list[TeamHit] = []
        if self._alias_re is not None:
            for m in self._alias_re.finditer(line.text):
                ids = frozenset(self.aliases[m.group(0)])
                hits.append(TeamHit(ids, m.start(), m.end(), _in_parens(line.text, m.start())))
        if self._abbr_re is not None:
            for m in self._abbr_re.finditer(line.text):
                written = line.original(m.start(), m.end())
                ids_found = self.abbreviations.get(written)
                if ids_found is None or any(h.start < m.end() and m.start() < h.end for h in hits):
                    continue
                hits.append(
                    TeamHit(
                        frozenset(ids_found), m.start(), m.end(), _in_parens(line.text, m.start())
                    )
                )
        return sorted(hits, key=lambda h: h.start)

    def player_hits(self, line: Folded) -> list[tuple[str, int, int]]:
        if self._player_re is None:
            return []
        found = []
        for m in self._player_re.finditer(line.text):
            for player_id in sorted(self.player_names[m.group(0)]):
                found.append((player_id, m.start(), m.end()))
        return found


def _in_parens(text: str, position: int) -> bool:
    depth = 0
    for char in text[:position]:
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
    return depth > 0


# ------------------------------------------------------------------ the result
@dataclass(frozen=True)
class TeamHit:
    #: More than one id: an alias of several teams (``ambiguous_team``).
    team_ids: frozenset[str]
    start: int
    end: int
    in_parens: bool


@dataclass(frozen=True)
class Token:
    kind: str
    start: int
    end: int


@dataclass
class LegLine:
    """One leg line as read. Spans are positions in ``folded.text``."""

    position: int
    text: str
    folded: Folded
    #: American prices on the line, in order (``even`` is +100).
    prices: list[int] = field(default_factory=list)
    spreads: list[float] = field(default_factory=list)
    #: (``over`` or ``under``, points).
    totals: list[tuple[str, float]] = field(default_factory=list)
    tokens: list[Token] = field(default_factory=list)
    moneyline_word: bool = False
    draw_word: bool = False
    #: How many draw words stand outside the names, and whether one is joined to a word
    #: by ``/`` (rule 4).
    draw_count: int = 0
    draw_joined: bool = False
    bare_total_word: bool = False
    unsupported: bool = False
    players: list[str] = field(default_factory=list)
    teams: list[TeamHit] = field(default_factory=list)
    #: A digit outside every read token and team alias (rule 2).
    leftover_digit: bool = False
    #: Words (with a letter) that are none of the things rule 4 lists, as written.
    leftover_words: list[str] = field(default_factory=list)
    #: Symbols outside :data:`ALLOWED_MARKS`, outside every token and name (rule 5).
    leftover_marks: list[str] = field(default_factory=list)

    @property
    def offered(self) -> int | None:
        """The price on the slip when there is exactly one."""
        return self.prices[0] if len(self.prices) == 1 else None


@dataclass
class ParsedSlip:
    legs: list[LegLine]
    stake: Decimal | None
    sportsbook_text: str | None
    sportsbook_key: str | None
    #: Every parlay total line's price.
    totals: list[int]
    ignored_lines: list[str]
    #: Every leg count a header states (``Parlay (2 legs)``), in order.
    leg_counts: list[int] = field(default_factory=list)
    #: Whether the slip says it is a parlay: a parlay total line, or a header with a parlay
    #: word or a count of 2 or more.
    parlay_stated: bool = False

    @property
    def offered_rule(self) -> str:
        if not self.totals:
            return "product_of_legs"
        return "slip_total" if len(set(self.totals)) == 1 else "unclear"

    @property
    def offered_total(self) -> int | None:
        return self.totals[0] if self.offered_rule == "slip_total" else None

    @property
    def stated_legs(self) -> int | None:
        """The leg count the slip states, for ``check.slip``: ``None`` when no header states
        one; when headers disagree, the first count that differs from the legs read."""
        if not self.leg_counts:
            return None
        return next((c for c in self.leg_counts if c != len(self.legs)), self.leg_counts[0])


# ------------------------------------------------------------------ reading
def _read_tokens(line: Folded) -> tuple[list[Token], dict[str, list[object]]]:
    text = line.text
    taken: list[tuple[int, int]] = []
    tokens: list[Token] = []
    values: dict[str, list[object]] = {"price": [], "spread": [], "total": []}

    def free(start: int, end: int) -> bool:
        return all(end <= s or start >= e for s, e in taken)

    for m in _TOTAL.finditer(text):
        if free(m.start(), m.end()):
            side = "over" if m.group(1) in ("over", "o") else "under"
            values["total"].append((side, float(m.group(2))))
            taken.append((m.start(), m.end()))
            tokens.append(Token("total", m.start(), m.end()))
    for m in _PRICE.finditer(text):
        number = int(m.group(1) + m.group(2))
        if abs(number) >= 100 and free(m.start(), m.end()):
            values["price"].append(100 if number == -100 else number)
            taken.append((m.start(), m.end()))
            tokens.append(Token("price", m.start(), m.end()))
    for m in _EVEN.finditer(text):
        if free(m.start(), m.end()):
            values["price"].append(100)
            taken.append((m.start(), m.end()))
            tokens.append(Token("price", m.start(), m.end()))
    for m in _SPREAD.finditer(text):
        spread = float(m.group(1) + m.group(2))
        if abs(spread) <= MAX_SPREAD and free(m.start(), m.end()):
            values["spread"].append(spread)
            taken.append((m.start(), m.end()))
            tokens.append(Token("spread", m.start(), m.end()))
    for m in _PICK.finditer(text):
        if free(m.start(), m.end()):
            values["spread"].append(0.0)
            taken.append((m.start(), m.end()))
            tokens.append(Token("spread", m.start(), m.end()))
    for m in _MONEYLINE.finditer(text):
        if free(m.start(), m.end()):
            taken.append((m.start(), m.end()))
            tokens.append(Token("moneyline", m.start(), m.end()))
    tokens.sort(key=lambda t: t.start)
    return tokens, values


def read_leg(position: int, raw: str, folded: Folded, lexicon: Lexicon) -> LegLine:
    tokens, values = _read_tokens(folded)
    leg = LegLine(position=position, text=raw, folded=folded, tokens=tokens)
    leg.prices = [int(v) for v in values["price"]]  # type: ignore[call-overload]
    leg.spreads = [float(v) for v in values["spread"]]  # type: ignore[arg-type]
    leg.totals = list(values["total"])  # type: ignore[arg-type]
    leg.moneyline_word = any(t.kind == "moneyline" for t in tokens)
    text = folded.text
    players = lexicon.player_hits(folded)
    leg.players = [p for p, _, _ in players]
    leg.teams = lexicon.team_hits(folded)
    names = [(h.start, h.end) for h in leg.teams] + [(s, e) for _, s, e in players]

    def outside_names(pattern: re.Pattern[str]) -> list[tuple[int, int]]:
        """The matches of ``pattern`` that are not part of a team or player name."""
        return [
            (m.start(), m.end())
            for m in pattern.finditer(text)
            if not any(s <= m.start() < e for s, e in names)
        ]

    draws = outside_names(_DRAW)
    unsupported = outside_names(_UNSUPPORTED)
    total_words = outside_names(_TOTAL_WORD)
    leg.draw_word = bool(draws)
    leg.draw_count = len(draws)
    leg.draw_joined = any(
        text[:start].rstrip().endswith("/") or text[end:].lstrip().startswith("/")
        for start, end in draws
    )
    leg.unsupported = bool(unsupported)
    total_spans = [(t.start, t.end) for t in tokens if t.kind == "total"]
    leg.bare_total_word = any(
        not any(s <= start < e for s, e in total_spans) for start, _ in total_words
    )
    consumed = [(t.start, t.end) for t in tokens] + names
    leg.leftover_digit = any(
        not any(s <= m.start() < e for s, e in consumed) for m in _DIGIT.finditer(text)
    )
    consumed += draws + unsupported + total_words + outside_names(_FILLER)
    leg.leftover_words = [
        folded.original(m.start(), m.end())
        for m in _WORD.finditer(text)
        if not m.group(0).isdigit()
        and not any(s <= m.start() and m.end() <= e for s, e in consumed)
    ]
    leg.leftover_marks = [
        char
        for position, char in enumerate(text)
        if not char.isspace()
        and not _WORD.match(char)
        and char not in ALLOWED_MARKS
        and not any(s <= position < e for s, e in consumed)
    ]
    return leg


def _looks_like_a_bet(leg: LegLine) -> bool:
    """Whether a leg line names a team or player, or holds a price, line or market word. A
    slip with no such line is no slip at all (``no_legs_found``); in a slip with one, every
    leg line is kept, whatever it holds."""
    return bool(
        leg.teams
        or leg.players
        or leg.prices
        or leg.spreads
        or leg.totals
        or leg.moneyline_word
        or leg.draw_word
        or leg.unsupported
        or leg.bare_total_word
    )


def _header(text: str) -> tuple[bool, int | None, bool]:
    """Whether a folded line is a header, the leg count it states and whether it says the
    slip is a parlay. A header is made only of :data:`HEADER_WORDS` and at most one count."""
    counts = _LEG_COUNT.findall(text)
    rest = _LEG_COUNT.sub(" ", text)
    words = _WORD.findall(rest)
    if len(counts) > 1 or _DIGIT.search(rest) or any(w not in _HEADER_SET for w in words):
        return False, None, False
    count = int(counts[0]) if counts else None
    parlay = bool(_PARLAY_HEADER.intersection(words)) or (count is not None and count >= 2)
    return True, count, parlay


def _is_parlay_total(leg: LegLine) -> bool:
    """A line of :data:`PARLAY_TOTAL_WORDS` and exactly one price, and nothing else: no
    name, spread, total, other word or digit."""
    if leg.teams or leg.players or leg.spreads or leg.totals or len(leg.prices) != 1:
        return False
    if leg.leftover_digit or leg.leftover_marks:
        return False
    price = next(t for t in leg.tokens if t.kind == "price")
    # Every word but the price itself, whatever else it might be read as (a market word,
    # a filler word, an unsupported phrase), must be a parlay total word.
    words = [
        m.group(0)
        for m in _WORD.finditer(leg.folded.text)
        if not (price.start <= m.start() and m.end() <= price.end)
    ]
    return all(w in _PARLAY_TOTAL_SET for w in words) and bool(
        _PARLAY_TOTAL_NEEDS.intersection(words)
    )


def _money(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def parse(text: str, lexicon: Lexicon) -> ParsedSlip:
    """Every line of the slip, classified. Raises :class:`SlipRefused` for a slip that is
    too long or holds no leg."""
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    if len(lines) > MAX_LINES or any(len(line) > MAX_LINE_CHARS for line in lines):
        raise SlipRefused(
            "slip_too_long",
            f"A slip may have at most {MAX_LINES} lines of at most {MAX_LINE_CHARS} characters.",
            {"max_lines": MAX_LINES, "max_line_chars": MAX_LINE_CHARS},
        )
    legs: list[LegLine] = []
    stake: Decimal | None = None
    book_text: str | None = None
    book_key: str | None = None
    totals: list[int] = []
    ignored: list[str] = []
    counts: list[int] = []
    parlay_header = False
    for raw in lines:
        folded = fold_with_map(raw)
        text = folded.text
        stake_match = _STAKE.match(text)
        if stake_match:
            stake = _money(stake_match.group(1))
            continue
        book = _BOOK_PREFIX.match(text)
        if book or text in lexicon.sportsbooks:
            name = folded.original(book.start(1), len(text)).strip() if book else raw
            book_text = name[:MAX_SPORTSBOOK_CHARS] or None
            book_key = lexicon.sportsbooks.get(fold_key(name)) if name else None
            continue
        if _PAYOUT.match(text) or not _WORD.search(text):
            ignored.append(raw)
            continue
        is_header, count, says_parlay = _header(text)
        if is_header:
            ignored.append(raw)
            if count is not None:
                counts.append(count)
            parlay_header = parlay_header or says_parlay
            continue
        leg = read_leg(len(legs), raw, folded, lexicon)
        if _is_parlay_total(leg):
            totals.append(leg.prices[0])
            continue
        # Every other line may be a leg, and is kept as one.
        legs.append(leg)
    if not any(_looks_like_a_bet(leg) for leg in legs):
        raise SlipRefused("no_legs_found", "No bet was found in this slip.")
    if len(legs) > MAX_LEGS:
        raise SlipRefused(
            "too_many_legs", f"A slip may have at most {MAX_LEGS} legs.", {"max": MAX_LEGS}
        )
    return ParsedSlip(
        legs,
        stake,
        book_text,
        book_key,
        totals,
        ignored,
        leg_counts=counts,
        parlay_stated=parlay_header or bool(totals),
    )


def leg_texts(slip: ParsedSlip) -> Sequence[str]:
    return [leg.text for leg in slip.legs]
