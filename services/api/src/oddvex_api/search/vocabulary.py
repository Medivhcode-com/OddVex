"""The fixed word tables of market search, normalised and checked when the module loads.

Every table is a tuple of ``(phrase, value)``. A phrase in two tables, or twice in one,
a game value that is not an event market, a not-carried entry without a reason and an
``other_market`` entry without a market key all stop the module from loading.

This wording is product wording written by the build session (OQ-113).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..providers.base import EVENT_MARKETS
from . import entities
from .text import normalise


@dataclass(frozen=True, slots=True)
class GameWord:
    market: str
    #: Only for a league that has a draw.
    draw: bool = False
    #: Only for a team in this league ("puck line": nhl, "run line": mlb).
    league: str | None = None
    #: How the word is named in a sentence ("Puck line"); ``None``: the market's label.
    label: str | None = None


@dataclass(frozen=True, slots=True)
class NotCarried:
    reason: str
    #: ``other_market`` only: the provider key the word means, and its plain name.
    market: str | None = None
    name: str | None = None


def _expand(prefixes: tuple[str, ...], numbers: range, suffixes: tuple[str, ...]) -> list[str]:
    return [f"{p}{n}{s}" for n in numbers for p in prefixes for s in suffixes]


def _game() -> list[tuple[str, GameWord]]:
    words: list[tuple[str, GameWord]] = []
    for phrase in ("moneyline", "money line", "ml", "to win", "winner"):
        words.append((phrase, GameWord("moneyline")))
    for phrase in ("spread", "spreads", "point spread", "handicap", "ats"):
        words.append((phrase, GameWord("spread")))
    words.append(("puck line", GameWord("spread", league="nhl", label="Puck line")))
    words.append(("run line", GameWord("spread", league="mlb", label="Run line")))
    for phrase in (
        "total",
        "totals",
        "over under",
        "o u",
        "total points",
        "total runs",
        "total goals",
        "game total",
    ):
        words.append((phrase, GameWord("total")))
    for phrase in ("draw", "tie"):
        words.append((phrase, GameWord("moneyline", draw=True, label="Draw")))
    return words


_EXTRA_PROP_WORDS: tuple[tuple[str, str], ...] = (
    ("pts", "points"),
    ("point", "points"),
    ("reb", "rebounds"),
    ("rebs", "rebounds"),
    ("rebound", "rebounds"),
    ("ast", "assists"),
    ("asts", "assists"),
    ("assist", "assists"),
    ("3s", "threes"),
    ("3pm", "threes"),
    ("made threes", "threes"),
    ("ks", "strikeouts"),
    ("strikeout", "strikeouts"),
    ("sog", "shots"),
    ("shots on goal", "shots"),
    ("shot", "shots"),
    ("passing yds", "passing_yards"),
    ("pass yds", "passing_yards"),
    ("rushing yds", "rushing_yards"),
    ("rush yds", "rushing_yards"),
    ("rec", "receptions"),
    ("reception", "receptions"),
    ("receiving yards", "receiving_yards"),
    ("rec yds", "receiving_yards"),
    ("receiving yds", "receiving_yards"),
)

_PART_OF_GAME: tuple[str, ...] = (
    "first half",
    "1st half",
    "1h",
    "second half",
    "2nd half",
    "2h",
    "halftime",
    "half time",
    "first quarter",
    "1st quarter",
    "second quarter",
    "2nd quarter",
    "third quarter",
    "3rd quarter",
    "fourth quarter",
    "4th quarter",
    "quarter",
    *_expand(("q",), range(1, 5), ("",)),
    *_expand(("",), range(1, 5), ("q",)),
    "first period",
    "1st period",
    "second period",
    "2nd period",
    "third period",
    "3rd period",
    "period",
    *_expand(("p",), range(1, 4), ("",)),
    *_expand(("",), range(1, 4), ("p",)),
    "first 5",
    "first five",
    "f5",
    "first inning",
    "1st inning",
    "inning",
    "innings",
    "nrfi",
    "yrfi",
)

#: (phrases, market key, plain name). The plain name goes in "OddVex does not carry
#: {name} markets." The key lets a provider that carries the market reach it.
_OTHER_MARKETS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        ("touchdown", "touchdowns", "td", "tds", "anytime td", "anytime touchdown"),
        "touchdowns",
        "touchdown",
    ),
    (("first touchdown",), "first_touchdown", "first touchdown"),
    (("passing touchdowns",), "passing_touchdowns", "passing touchdown"),
    (("interceptions", "ints"), "interceptions", "interception"),
    (("completions",), "completions", "completion"),
    (("attempts",), "attempts", "attempt"),
    (("longest",), "longest", "longest play"),
    (("steals",), "steals", "steals"),
    (("blocks",), "blocks", "blocks"),
    (("turnovers",), "turnovers", "turnover"),
    (("pra", "points rebounds assists"), "points_rebounds_assists", "points, rebounds and assists"),
    (("double double",), "double_double", "double-double"),
    (("triple double",), "triple_double", "triple-double"),
    (("home run", "home runs", "hr", "hrs"), "home_runs", "home run"),
    (("rbi", "rbis"), "rbis", "RBI"),
    (("total bases",), "total_bases", "total bases"),
    (("stolen bases",), "stolen_bases", "stolen base"),
    (("walks",), "walks", "walks"),
    (("runs",), "runs", "runs"),
    (("saves",), "saves", "saves"),
    (("goals", "goal", "goalscorer", "anytime goal"), "goals", "goalscorer"),
    (("first goal",), "first_goal", "first goal"),
    (("first basket",), "first_basket", "first basket"),
    (("fantasy",), "fantasy_score", "fantasy"),
    (("race to",), "race_to", "race to"),
    (("next goal",), "next_goal", "next goal"),
    (("winning margin",), "winning_margin", "winning margin"),
    (("exact score", "correct score"), "correct_score", "correct score"),
    (("both teams to score", "btts"), "both_teams_to_score", "both teams to score"),
    (("double chance",), "double_chance", "double chance"),
    (("draw no bet",), "draw_no_bet", "draw no bet"),
)


def _not_carried() -> list[tuple[str, NotCarried]]:
    words: list[tuple[str, NotCarried]] = [(p, NotCarried("part_of_game")) for p in _PART_OF_GAME]
    words += [(p, NotCarried("team_total")) for p in ("team total", "team totals", "tt")]
    words += [
        (p, NotCarried("futures"))
        for p in (
            "futures",
            "future",
            "championship",
            "title",
            "mvp",
            "award",
            "rookie of the year",
            "win total",
            "season wins",
            "to win the championship",
        )
    ]
    words += [
        (p, NotCarried("alternate_lines"))
        for p in ("alt", "alternate", "alt line", "alt lines", "alternate lines")
    ]
    words += [
        (p, NotCarried("parlay"))
        for p in ("parlay", "parlays", "sgp", "same game parlay", "teaser")
    ]
    for phrases, market, name in _OTHER_MARKETS:
        words += [(p, NotCarried("other_market", market, name)) for p in phrases]
    return words


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

_RAW_TABLES: dict[str, list[tuple[str, object]]] = {
    "game": list(_game()),
    "prop": [*entities.MARKET_WORDS, *_EXTRA_PROP_WORDS],
    "not_carried": list(_not_carried()),
    "opponent": [(p, None) for p in ("vs", "v", "versus", "against", "at")],
    "date": [
        (p, None)
        for p in (
            "today",
            "tonight",
            "tomorrow",
            "yesterday",
            "next",
            "weekend",
            "week",
            *_DAYS,
            "mon",
            "tue",
            "tues",
            "wed",
            "thu",
            "thur",
            "thurs",
            "fri",
            "sat",
            "sun",
        )
    ],
    "filler": [
        (p, None)
        for p in (
            "a",
            "an",
            "the",
            "and",
            "of",
            "for",
            "in",
            "on",
            "to",
            "me",
            "my",
            "show",
            "find",
            "get",
            "see",
            "what",
            "whats",
            "is",
            "are",
            "how",
            "many",
            "much",
            "will",
            "does",
            "do",
            "his",
            "her",
            "their",
            "about",
            "with",
            "please",
            "odds",
            "line",
            "lines",
            "price",
            "prices",
            "prop",
            "props",
            "bet",
            "bets",
            "betting",
            "market",
            "markets",
            "player",
            "team",
            "game",
            "games",
            "match",
            "last",
            "over",
            "under",
            "o",
            "u",
            "stat",
            "stats",
            "number",
            "numbers",
            "full",
            "hit rate",
            "hit rates",
        )
    ],
}


def _normalised(table: str) -> dict[str, object]:
    out: dict[str, object] = {}
    for phrase, value in _RAW_TABLES[table]:
        key = normalise(phrase)
        if not key or key in out:
            raise RuntimeError(f"search vocabulary: {phrase!r} is empty or twice in {table}")
        out[key] = value
    return out


def _check() -> dict[str, dict[str, object]]:
    tables = {name: _normalised(name) for name in _RAW_TABLES}
    seen: dict[str, str] = {}
    for name, table in tables.items():
        for phrase in table:
            if phrase in seen:
                raise RuntimeError(
                    f"search vocabulary: {phrase!r} is in both {seen[phrase]} and {name}"
                )
            seen[phrase] = name
    for phrase, value in tables["game"].items():
        if not isinstance(value, GameWord) or value.market not in EVENT_MARKETS:
            raise RuntimeError(f"search vocabulary: game word {phrase!r} has no event market")
    for phrase, value in tables["not_carried"].items():
        if not isinstance(value, NotCarried) or not value.reason:
            raise RuntimeError(f"search vocabulary: {phrase!r} has no reason")
        if value.reason == "other_market" and not (value.market and value.name):
            raise RuntimeError(f"search vocabulary: {phrase!r} has no market key")
    return tables


_TABLES = _check()

GAME_WORDS: dict[str, GameWord] = {
    k: v for k, v in _TABLES["game"].items() if isinstance(v, GameWord)
}
PROP_WORDS: dict[str, str] = {k: str(v) for k, v in _TABLES["prop"].items()}
NOT_CARRIED: dict[str, NotCarried] = {
    k: v for k, v in _TABLES["not_carried"].items() if isinstance(v, NotCarried)
}
OPPONENT_WORDS: frozenset[str] = frozenset(_TABLES["opponent"])
DATE_WORDS: frozenset[str] = frozenset(_TABLES["date"])
FILLER: frozenset[str] = frozenset(_TABLES["filler"])
#: Every phrase of every table (an abbreviation equal to one of these is the word).
ALL_PHRASES: frozenset[str] = frozenset().union(*(set(t) for t in _TABLES.values()))

#: The keys that, with a team and no player, mean a team total.
SCORE_UNITS: frozenset[str] = frozenset({"points", "runs", "goals"})

MARKET_LABELS: dict[str, str] = {
    "moneyline": "Moneyline",
    "spread": "Spread",
    "total": "Total (game)",
    "points": "Points",
    "rebounds": "Rebounds",
    "assists": "Assists",
    "threes": "Threes made",
    "passing_yards": "Passing yards",
    "rushing_yards": "Rushing yards",
    "receiving_yards": "Receiving yards",
    "receptions": "Receptions",
    "hits": "Hits",
    "strikeouts": "Strikeouts",
    "shots": "Shots",
}

LEAGUE_LABELS: dict[str, str] = {
    "nba": "NBA",
    "nfl": "NFL",
    "mlb": "MLB",
    "nhl": "NHL",
    "soccer": "Soccer",
}


def market_label(key: str) -> str:
    """The label of a market key; a key not listed is labelled from its text."""
    label = MARKET_LABELS.get(key)
    if label is not None:
        return label
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else key


def league_label(key: str) -> str:
    return LEAGUE_LABELS.get(key, key.upper())


def static_words_for(key: str) -> list[str]:
    """Every static phrase that reaches prop key ``key`` (the derived phrase aside)."""
    words = [p for p, k in PROP_WORDS.items() if k == key]
    words += [p for p, v in NOT_CARRIED.items() if v.market == key]
    return words
