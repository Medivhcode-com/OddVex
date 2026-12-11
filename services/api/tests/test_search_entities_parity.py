"""The assistant's matching moved to ``search/entities.py`` (F13). With their defaults the
moved helpers must answer exactly as the old engine code did. The old code is copied
verbatim below and compared over a generated corpus."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from oddvex_api.providers import Player, SyntheticProvider, Team
from oddvex_api.search import entities

# ------------------------------------------------- verbatim copy of the old engine code
_MARKET_WORDS: tuple[tuple[str, str], ...] = (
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


def _word_in(needle: str, haystack: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack) is not None


def _find_team(teams: list[Team], original: str, text: str) -> Team | None:
    for attribute in ("name", "nickname", "city"):
        candidates = sorted(teams, key=lambda t: -len(getattr(t, attribute)))
        for team in candidates:
            if _word_in(getattr(team, attribute).lower(), text):
                return team
    tokens = set(re.findall(r"\b[A-Z]{3}\b", original))
    for team in teams:
        if team.abbreviation in tokens:
            return team
    return None


def _find_players(players: list[Player], text: str) -> list[Player]:
    full = [p for p in players if _word_in(p.name.lower(), text)]
    if full:
        return full
    return [p for p in players if _word_in(p.name.lower().split()[-1], text)]


# ----------------------------------------------------------------------- corpus
PROVIDER = SyntheticProvider(seed=20260101, clock=lambda: datetime(2026, 3, 14, 19, 30, tzinfo=UTC))
TEAMS = PROVIDER.list_teams()
PLAYERS = PROVIDER.list_players()

#: Messages used in tests/test_api_assistant.py, copied. The templated ones are filled in
#: with every team and player below.
ASSISTANT_MESSAGES = [
    "Give me a lock for tonight",
    "What is expected value?",
    "any line movement today?",
    "explain no-vig odds",
    "help",
    "how are my bets doing?",
    "remove the vig from -150 and +130",
    "what are the best odds tonight",
    "what is the juice?",
    "what's my ROI?",
    "what's my record?",
    "what's the EV of -110 at 55%?",
    "what's the hit rate for that guy",
]
ASSISTANT_TEAM_TEMPLATES = ("Who has the best odds for the {}?", "How has the line moved for {}?")
ASSISTANT_PLAYER_TEMPLATES = (
    "How has {} done on rebounds over his last 5?",
    "{} trend",
    "{} this season",
    "{} points",
)

TEAM_TEMPLATES = (
    "{}",
    "best odds for the {}",
    "{} spread tonight",
    "what's the moneyline on the {}?",
    "line movement {} vs someone",
    "{}s and {}",
)
PLAYER_TEMPLATES = ("{} points", "{} rebounds last 10", "how is {} doing?", "{}-{} 3-pointers")
EXTRA = [
    "",
    " ",
    "HCT",
    "hct",
    "HCTX",
    "xHCT",
    "IRV PSL",
    "123 tides456",
    "tidewelltidewell",
    "tidewell-tidewell",
    "a.b,c;d",
    "Tides\u00f8",
    "\u00f8tides",
    "tides_",
    "TIDES",
]


def corpus() -> list[str]:
    messages = list(ASSISTANT_MESSAGES) + EXTRA
    for team in TEAMS:
        messages += [t.format(team.name) for t in ASSISTANT_TEAM_TEMPLATES]
        for value in (team.name, team.nickname, team.city, team.abbreviation):
            for template in TEAM_TEMPLATES:
                messages.append(template.format(value, value))
    for player in PLAYERS:
        messages += [t.format(player.name) for t in ASSISTANT_PLAYER_TEMPLATES]
        for value in (player.name, player.name.split()[-1]):
            for template in PLAYER_TEMPLATES:
                messages.append(template.format(value, value))
    return messages


CORPUS = corpus()


def test_the_corpus_is_large() -> None:
    assert len(CORPUS) > 2_000


def test_market_words_are_unchanged() -> None:
    assert entities.MARKET_WORDS == _MARKET_WORDS


@pytest.mark.parametrize("case", ["lower", "original"])
def test_find_team_and_find_players_match_the_old_code(case: str) -> None:
    for message in CORPUS:
        text = " ".join(message.lower().split()) if case == "lower" else message
        assert entities.find_team(TEAMS, message, text) == _find_team(TEAMS, message, text), text
        assert entities.find_players(PLAYERS, text) == _find_players(PLAYERS, text), text


def test_word_in_matches_the_old_regex() -> None:
    needles = ["", "tides", "a", "hct", "3-pointers", "tide", "s", ".", "b,c", "\u00f8"]
    needles += [t.name.lower() for t in TEAMS] + [p.name.lower().split()[-1] for p in PLAYERS]
    haystacks = [m.lower() for m in CORPUS[:400]] + ["aaaa", "a a a", "tidestides tides"]
    for needle in needles:
        for haystack in haystacks:
            assert entities.word_in(needle, haystack) == _word_in(needle, haystack), (
                needle,
                haystack,
            )


def test_word_spans_find_overlapping_occurrences() -> None:
    assert entities.word_spans("aa", "aa aa") == [(0, 2), (3, 5)]
    assert entities.word_spans("a a", "a a a") == [(0, 3), (2, 5)]
