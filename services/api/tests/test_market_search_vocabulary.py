"""F13's word tables: every known prop key is reachable and labelled, and the tables are
consistent. The replay builder's keys are read with ``ast``, not imported."""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from oddvex_api.providers import EVENT_MARKETS, SyntheticProvider
from oddvex_api.providers.normalize import _STAT_KEYS
from oddvex_api.search import vocabulary
from oddvex_api.search.text import normalise, surname_key, token_spans

API_ROOT = Path(__file__).parents[1]


def _replay_keys() -> set[str]:
    tree = ast.parse((API_ROOT / "scripts" / "build_replay_data.py").read_text("utf-8"))
    keys: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id in ("_PRIMARY", "_SECONDARY")
            and node.value is not None
        ):
            keys.update(
                constant.value
                for constant in ast.walk(node.value)
                if isinstance(constant, ast.Constant)
                and isinstance(constant.value, str)
                and constant.value.islower()
            )
    return keys


def known_prop_keys() -> set[str]:
    provider = SyntheticProvider(seed=20260101, clock=lambda: datetime(2026, 3, 14, tzinfo=UTC))
    keys = {k for league in provider.list_leagues() for k in league.prop_markets}
    keys |= set(_STAT_KEYS.values())
    keys |= _replay_keys()
    return keys


def test_the_replay_builder_keys_are_read() -> None:
    assert {"passing_yards", "rushing_yards", "receiving_yards", "receptions"} <= _replay_keys()


def test_every_game_word_is_an_event_market() -> None:
    assert vocabulary.GAME_WORDS
    for phrase, word in vocabulary.GAME_WORDS.items():
        assert word.market in EVENT_MARKETS, phrase


def test_every_other_market_word_names_its_key() -> None:
    others = [v for v in vocabulary.NOT_CARRIED.values() if v.reason == "other_market"]
    assert others
    assert all(v.market and v.name for v in others)


@pytest.mark.parametrize("key", sorted(known_prop_keys()))
def test_every_known_prop_key_has_a_static_word_and_a_label(key: str) -> None:
    assert vocabulary.static_words_for(key), key
    assert key in vocabulary.MARKET_LABELS, key


def test_no_phrase_is_in_two_tables() -> None:
    tables = [
        set(vocabulary.GAME_WORDS),
        set(vocabulary.PROP_WORDS),
        set(vocabulary.NOT_CARRIED),
        set(vocabulary.OPPONENT_WORDS),
        set(vocabulary.DATE_WORDS),
        set(vocabulary.FILLER),
    ]
    total = sum(len(t) for t in tables)
    assert len(set().union(*tables)) == total == len(vocabulary.ALL_PHRASES)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Tidewell's", "tidewell"),
        ("Tidewell\u2019s", "tidewell"),
        ("k's", "ks"),
        ("\u00c9vander", "evander"),
        ("\uff34\uff29\uff24\uff25", "tide"),
        ("o/u 25.5", "o u 25.5"),
        ("first-half", "first half"),
        ("3.5.", "3.5"),
        ("Bj\u00f8rn", "bj\u00f8rn"),
        ("  Brian   Robinson Jr.  ", "brian robinson jr"),
    ],
)
def test_normalise(raw: str, expected: str) -> None:
    assert normalise(raw) == expected
    assert normalise(normalise(raw)) == normalise(raw)


def test_normalising_every_vocabulary_phrase_is_idempotent() -> None:
    for phrase in vocabulary.ALL_PHRASES:
        assert normalise(phrase) == phrase


def test_surname_and_token_boundaries() -> None:
    assert surname_key("brian robinson jr") == "robinson"
    assert surname_key("kenneth walker iii") == "walker"
    assert surname_key("jr") == "jr"
    assert token_spans("lund", "\u00f8lund lund") == [(6, 10)]
    assert token_spans("", "anything") == []
