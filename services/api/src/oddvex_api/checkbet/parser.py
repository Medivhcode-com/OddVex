"""Reading a bet slip (F01): a fixed grammar, one leg per line, no language model.

The parser is the only reader of slip text; text that came out of a screenshot reader is
handed to it like any other. It classifies every line as a leg, a slip field (stake,
sportsbook, parlay total) or an ignored line, and reads each leg's tokens: prices, spread
lines, totals, market words, team aliases and player names. It decides nothing about
markets: :mod:`.matcher` does, conservatively, from what is read here.

**No line that may be a leg is ignored.** A line is ignored only when it is clearly not a
leg: a header made only of :data:`HEADER_WORDS` (with at most one leg count, as in
``Parlay (2 legs)``), a payout line (a word of :data:`PAYOUT_WORDS` and at most one amount
of money, with ``$`` or exactly two decimals: ``To win $80.12``, ``Cash out $9.50``, not
``To win 3``), a line with no letter or digit at all, or, in the one case below, a total
line, which names no team or player. A stake line (a word of
:data:`STAKE_WORDS` and one amount) is read as the stake. A total line is a line of
:data:`PARLAY_TOTAL_WORDS` and one price, nothing else; without a parlay word
(:data:`PARLAY_WORDS`), on a slip with no parlay header, beside a single leg at that leg's
own price it is that price; beside a single leg with no price of its own it is listed with
the ignored lines and its price is used for nothing; at another price it is a leg
(:func:`_legs_and_totals`). Every other line is a leg, so a line the grammar cannot read
is answered ``cannot price`` with a reason instead of being dropped, and the slip's
combined price and log draft then stop on it. A header's leg count, and whether a header
or a total line says the slip is a parlay, are kept (``stated_legs``, ``parlay_stated``)
so that ``check.slip`` can refuse a slip whose legs read do not add up to the slip it says
it is.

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
   own: written twice (``Draw/Draw``), joined to a word by any mark with no space
   between (``United/Draw``, ``United-Draw``, ``Draw&United``) or next to a ``/`` or
   ``|`` even with spaces around it (``Town / Draw``, ``Draw /United``, ``Town | Draw``),
   it is recorded
   (``draw_count``, ``draw_joined``) and the matcher refuses the leg. It is also a token
   (kind ``draw``), so between the two teams (``United Draw vs Town``, the ``/`` lost) it
   marks the first team as the pick and the matcher refuses the leg as the Draw.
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
#: The words a parlay total line may hold besides its one price; one of ``parlay``,
#: ``odds``, ``sgp`` or ``price`` must be there (``Total -119`` alone is not a total line).
PARLAY_TOTAL_WORDS = ("parlay", "odds", "sgp", "total", "combined", "price")
_PARLAY_TOTAL_SET = frozenset(PARLAY_TOTAL_WORDS)
_PARLAY_TOTAL_NEEDS = frozenset({"parlay", "odds", "sgp", "price"})
#: The words of a total line that say the slip is a parlay. ``Odds -119`` or ``Total odds
#: -119`` says nothing of the kind: on a straight bet's receipt it is the bet's own price.
PARLAY_WORDS = frozenset({"parlay", "sgp"})
#: Capitalised tokens that are never a team abbreviation.
RESERVED_TOKENS = frozenset(
    {"ML", "PK", "EV", "EVEN", "OT", "SGP", "TT", "O", "U", "Q1", "Q2", "Q3", "Q4", "F5", "1H"}
)

#: A stake line: a stake word and one amount (optionally with what it pays). The one place
#: a stake is read from; every word of :data:`STAKE_WORDS` is read here.
STAKE_WORDS = ("stake", "risk", "wager", "bet amount", "amount", "total wager", "total stake")
_STAKE = re.compile(
    r"^(?:"
    + "|".join(re.escape(w) for w in sorted(STAKE_WORDS, key=lambda w: (-len(w), w)))
    + r")\s?:?\s?(?:usd\s?)?\$?"
    r"((?:\d{1,3}(?:,\d{3})+|\d{1,7})(?:\.\d{1,2})?)(?:\s?usd)?"
    r"(?:\s(?:to win|to pay|payout)\s?:?\s?\$?(?:\d{1,3}(?:,\d{3})+|\d{1,9})(?:\.\d{1,2})?)?$"
)
#: The words of a payout line.
PAYOUT_WORDS = (
    "to win",
    "to pay",
    "to return",
    "payout",
    "total payout",
    "potential payout",
    "est payout",
    "est. payout",
    "estimated payout",
    "potential win",
    "potential winnings",
    "winnings",
    "potential return",
    "total return",
    "returns",
    "cash out",
    "cashout",
)
_AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d{1,9})"
#: An amount of money: with ``$`` (and at most two decimals), or with exactly two decimals.
#: ``3`` alone is not one: it may be part of a short leg.
_MONEY = r"(?:usd\s?)?(?:\$\s?" + _AMOUNT + r"(?:\.\d{1,2})?|" + _AMOUNT + r"\.\d{2})(?:\s?usd)?"
#: A payout line: a payout word and, at most, one amount of money, nothing else. ``To win
#: the title: ...`` and ``To win 3`` are not payout lines (each is kept as a leg).
_PAYOUT = re.compile(
    r"^(?:"
    + "|".join(re.escape(w) for w in sorted(PAYOUT_WORDS, key=lambda w: (-len(w), w)))
    + r")(?:\s?:?\s?"
    + _MONEY
    + r")?$"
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
    #: by a mark or stands next to a ``/`` or ``|`` (rule 4, :func:`_joined`,
    #: :func:`_slash_beside`).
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
    #: The lines read as clearly not a leg, in slip order: headers, payout lines, lines
    #: with no letter or digit, and a total line without a parlay word beside a single leg
    #: that has no price of its own (:func:`_legs_and_totals`).
    ignored_lines: list[str]
    #: Every leg count a header states (``Parlay (2 legs)``), in order.
    leg_counts: list[int] = field(default_factory=list)
    #: Whether the slip says it is a parlay: a total line with a parlay word, or a header
    #: with a parlay word or a count of 2 or more. ``Odds -119`` alone says nothing of it.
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
    read = [(t.start, t.end) for t in tokens]
    leg.draw_joined = any(
        _joined(text, start, end, read) or _slash_beside(text, start, end) for start, end in draws
    )
    # A draw word is a token too: between the two teams it marks the first as the pick, as
    # a price does, so the line is not read as the draw of the whole game (the matcher).
    leg.tokens = sorted([*tokens, *(Token("draw", s, e) for s, e in draws)], key=lambda t: t.start)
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


def _joined(text: str, start: int, end: int, read: Sequence[tuple[int, int]]) -> bool:
    """Whether the word at ``text[start:end]`` is joined to a word on either side by marks:
    one or more characters that are neither a space nor a word character, with no space
    between them and that word (``united-draw``, ``draw/town``, ``united&draw``). A mark of
    a read token (the sign of ``draw +240``'s price) is not a mark here, and a token is not
    a word."""

    def in_token(position: int) -> bool:
        return any(s <= position < e for s, e in read)

    def mark(position: int) -> bool:
        char = text[position]
        return not char.isspace() and not _WORD.match(char) and not in_token(position)

    def word(position: int) -> bool:
        return _WORD.match(text[position]) is not None and not in_token(position)

    before = start - 1
    while before >= 0 and mark(before):
        before -= 1
    if before < start - 1 and before >= 0 and word(before):
        return True
    after = end
    while after < len(text) and mark(after):
        after += 1
    return after > end and after < len(text) and word(after)


#: The marks that join a draw word even with spaces around them: the ``/`` of ``Town or
#: Draw`` and the ``|`` that text recognition often reads in its place.
_SLASHES = ("/", "|")
#: What may stand between a draw word and that mark: spaces, brackets, quotes, dashes.
_SLASH_GAP = " ()[]'\u2019\"-"


def _slash_beside(text: str, start: int, end: int) -> bool:
    """Whether a ``/`` or ``|`` stands next to the word at ``text[start:end]`` with nothing
    but spaces, brackets, quotes or dashes between them (``Town / Draw``, ``Draw /Town``,
    ``Town / (Draw)``, ``Town | Draw``, ``Town / - Draw``): the usual way to write the
    double chance ``Town or Draw``. Unlike the other marks of :func:`_joined`, these join
    with spaces around them, as ``/`` did in round 2. ``Rovers/Town draw`` is not joined:
    the slash there is not next to the draw word, and ``A vs B - Draw`` has no slash."""
    return text[:start].rstrip(_SLASH_GAP).endswith(_SLASHES) or text[end:].lstrip(
        _SLASH_GAP
    ).startswith(_SLASHES)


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


def _parlay_total(leg: LegLine) -> bool | None:
    """Whether a line is a total line, a line of :data:`PARLAY_TOTAL_WORDS` and exactly one
    price and nothing else (no name, spread, total, other word or digit): ``None`` when it
    is not one, else whether it holds a parlay word (:data:`PARLAY_WORDS`)."""
    if leg.teams or leg.players or leg.spreads or leg.totals or len(leg.prices) != 1:
        return None
    if leg.leftover_digit or leg.leftover_marks:
        return None
    price = next(t for t in leg.tokens if t.kind == "price")
    # Every word but the price itself, whatever else it might be read as (a market word,
    # a filler word, an unsupported phrase), must be a parlay total word.
    words = [
        m.group(0)
        for m in _WORD.finditer(leg.folded.text)
        if not (price.start <= m.start() and m.end() <= price.end)
    ]
    if not all(w in _PARLAY_TOTAL_SET for w in words) or not _PARLAY_TOTAL_NEEDS.intersection(
        words
    ):
        return None
    return bool(PARLAY_WORDS.intersection(words))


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
    #: Every leg line, and every total line with whether it holds a parlay word, in order.
    read: list[tuple[LegLine, bool | None]] = []
    stake: Decimal | None = None
    book_text: str | None = None
    book_key: str | None = None
    #: Every ignored line, with its place among the slip's lines.
    ignored: list[tuple[int, str]] = []
    #: The place of each line of ``read`` among the slip's lines.
    read_at: list[int] = []
    counts: list[int] = []
    parlay_header = False
    for at, raw in enumerate(lines):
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
            ignored.append((at, raw))
            continue
        is_header, count, says_parlay = _header(text)
        if is_header:
            ignored.append((at, raw))
            if count is not None:
                counts.append(count)
            parlay_header = parlay_header or says_parlay
            continue
        leg = read_leg(len(read), raw, folded, lexicon)
        # A total line, or any other line: every other line may be a leg, and is kept as one.
        read.append((leg, _parlay_total(leg)))
        read_at.append(at)
    legs, totals, parlay_total, unread = _legs_and_totals(read, parlay_header)
    ignored.extend((read_at[index], read[index][0].text) for index in unread)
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
        [raw for _, raw in sorted(ignored)],
        leg_counts=counts,
        parlay_stated=parlay_header or parlay_total,
    )


def _legs_and_totals(
    read: Sequence[tuple[LegLine, bool | None]], parlay_header: bool
) -> tuple[list[LegLine], list[int], bool, list[int]]:
    """The legs, the slip's total prices, whether a total line says the slip is a parlay,
    and the places in ``read`` of the total lines that are listed with the ignored lines.

    A total line with a parlay word is always a total, and so is any total line on a slip
    whose header says it is a parlay (a parlay word or a count of 2 or more:
    ``parlay_header``), so that a parlay read with one leg is still refused as
    ``legs_differ`` by ``check.slip``. Otherwise a total line without a parlay word (``Odds
    -119``, ``Total odds -119``) is the parlay's total beside two or more legs. Beside one
    leg at that leg's own price it is the leg's price and says nothing about a parlay.
    Beside one leg with no price of its own it may be the leg's price or a parlay's total
    with legs lost, so its price is used for nothing: it is not copied to the leg (which
    would price and draft the bet at what may be a parlay's price) and is not a total; the
    line is listed with the ignored lines, so the answer still shows it, and the leg, with
    no offered price, has no cost and no draft. At any other price its meaning is just as
    uncertain, and it is kept as a leg, which is answered ``cannot price``: the slip is then
    neither combined nor drafted."""
    legs = [leg for leg, total in read if total is None]
    single = len(legs) == 1 and not parlay_header
    one = legs[0].offered if single else None
    kept: list[LegLine] = []
    totals: list[int] = []
    unread: list[int] = []
    parlay = False
    for index, (leg, total) in enumerate(read):
        if total is None:
            kept.append(leg)
            continue
        if not total and single:
            if one is None:
                unread.append(index)
                continue
            if one != leg.prices[0]:
                kept.append(leg)
                continue
        totals.append(leg.prices[0])
        parlay = parlay or total
    for position, leg in enumerate(kept):
        leg.position = position
    return kept, totals, parlay, unread


def leg_texts(slip: ParsedSlip) -> Sequence[str]:
    return [leg.text for leg in slip.legs]
