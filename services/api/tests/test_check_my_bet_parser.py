"""F01: the slip parser and the matcher behind it, without the route.

The parser is a fixed grammar (no language model); these tests pin its three rules (signs
normalised, every number guarded, a moneyline only with a word or a price) and a
metamorphic check: every fixture leg the oracle matches, changed in ways that make it
doubtful, either keeps exactly the oracle's match or is not matched at all. Synthetic
teams of :class:`ControlledProvider` at ``FROZEN_NOW``.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

import pytest

from oddvex_api.checkbet.matcher import (
    TEXT_REASONS,
    Candidates,
    Resolved,
    match_leg,
    same_game,
    text_reason,
)
from oddvex_api.checkbet.parser import (
    MAX_LEGS,
    MAX_LINE_CHARS,
    MAX_LINES,
    MAX_TEXT_CHARS,
    Lexicon,
    SlipRefused,
    normalize,
    parse,
)
from oddvex_api.checkbet.service import lexicon_of

from .check_my_bet_support import SLIPS, oracle_match
from .fakes import ControlledProvider


@pytest.fixture(scope="module")
def world() -> tuple[Lexicon, Candidates, dict[str, Any]]:
    provider = ControlledProvider()
    leagues = {league.key: league for league in provider.list_leagues()}
    return lexicon_of(provider), Candidates.current(provider.list_events()), leagues


def _resolve(text: str, world: tuple[Lexicon, Candidates, dict[str, Any]]) -> list[Resolved]:
    lexicon, candidates, leagues = world
    slip = parse(text, lexicon)
    return same_game([match_leg(leg, lexicon, candidates, leagues) for leg in slip.legs])


def _key(item: Resolved) -> tuple[Any, ...] | None:
    if item.match is None or item.reason is not None:
        return None
    m = item.match
    return (m.event_id, m.market, m.outcome_key, m.line)


# ----------------------------------------------------------------- rule 1: signs
@pytest.mark.parametrize(
    "dash", ["\u2212", "\u2012", "\u2013", "\u2014", "\u2015", "\ufe63", "\uff0d"]
)
def test_every_minus_like_dash_reads_as_minus(dash: str, world: Any) -> None:
    plain = _resolve("Brackwater Ferrymen -3.5 -110 vs Granite Falls Boulders", world)
    odd = _resolve(f"Brackwater Ferrymen {dash}3.5 {dash}110 vs Granite Falls Boulders", world)
    assert _key(plain[0]) is not None
    assert _key(odd[0]) == _key(plain[0])
    assert odd[0].leg.prices == [-110] and odd[0].leg.spreads == [-3.5]


def test_a_fullwidth_plus_reads_as_plus(world: Any) -> None:
    (item,) = _resolve("Port Sable Lanterns \uff0b5.5 -110 vs Emberton Cinders", world)
    assert item.leg.spreads == [5.5] and _key(item) is not None
    assert normalize("\uff0b\u2212") == "+-"


# --------------------------------------------------------- rule 2: number guards
@pytest.mark.parametrize(
    ("text", "reason"),
    [
        # A dropped plus sign leaves a bare digit.
        ("Port Sable Lanterns 5.5 -110 vs Emberton Cinders", "unparsed"),
        # Quarter lines are not read as lines at all: the digits are left over.
        ("Port Sable Lanterns/Emberton Cinders Over 2.75 -110", "unparsed"),
        ("Port Sable Lanterns +5.25 -110 vs Emberton Cinders", "unparsed"),
        # A number glued to a letter, a point or a percent sign is not a number.
        ("Port Sable Lanterns x+5.5 -110 vs Emberton Cinders", "unparsed"),
        ("Port Sable Lanterns +5.5 -110% vs Emberton Cinders", "unparsed"),
        ("Port Sable Lanterns +5.5 -110.0 vs Emberton Cinders", "unparsed"),
        ("Port Sable Lanterns 2 +5.5 -110 vs Emberton Cinders", "unparsed"),
        # "Over" with no number is not a total.
        ("Port Sable Lanterns/Emberton Cinders Over -110", "unparsed"),
    ],
)
def test_a_number_the_grammar_does_not_read_leaves_the_leg_unparsed(
    text: str, reason: str, world: Any
) -> None:
    (item,) = _resolve(text, world)
    assert (item.match, item.reason) == (None, reason)


def test_two_prices_are_never_one_price(world: Any) -> None:
    (item,) = _resolve("Port Sable Lanterns +5.5 -110 -115 vs Emberton Cinders", world)
    assert item.reason == "two_prices"


# ------------------------------------------------------ rule 3: moneyline words
def test_a_moneyline_needs_a_word_or_a_price(world: Any) -> None:
    for text in (
        "Winterbourne Lodestars ML (vs Frostholm Glaciers)",
        "Winterbourne Lodestars moneyline (vs Frostholm Glaciers)",
        "Winterbourne Lodestars money line (vs Frostholm Glaciers)",
        "Winterbourne Lodestars -116 (vs Frostholm Glaciers)",
    ):
        (item,) = _resolve(text, world)
        assert item.reason is None and item.match is not None, text
        assert item.match.market == "moneyline", text
    (item,) = _resolve("Winterbourne Lodestars (vs Frostholm Glaciers)", world)
    assert (item.match, item.reason) == (None, "no_market")


def test_one_team_written_as_the_opponent_is_not_the_selection(world: Any) -> None:
    for text in (
        "+5.5 -110 vs Emberton Cinders",
        "ML -116 (Frostholm Glaciers)",
        "ML -116 @ Frostholm Glaciers",
    ):
        (item,) = _resolve(text, world)
        assert (item.match, item.reason) == (None, "no_selection"), text


# ------------------------------------------------------ rule 4: no word skipped
#: Lines that read like a main market but are not one (F01 review, round 1), and the reason
#: each gets. Every one of them was priced as a moneyline, a draw or a goals total before
#: rule 4.
NOT_THE_MAIN_MARKET = [
    ("Castlereach United vs Dunhallow Town Draw No Bet -150", "market_not_supported"),
    ("Castlereach United DNB -150 (vs Dunhallow Town)", "market_not_supported"),
    ("Castlereach United or Draw -250 (vs Dunhallow Town)", "market_not_supported"),
    ("Castlereach United double chance -250 (vs Dunhallow Town)", "market_not_supported"),
    ("Frostholm Glaciers to win in overtime +450 (vs Stonewick Gantries)", "market_not_supported"),
    ("Frostholm Glaciers regulation win +130 (vs Stonewick Gantries)", "market_not_supported"),
    ("Castlereach United win to nil +400 (vs Dunhallow Town)", "market_not_supported"),
    ("Castlereach United win both halves +600 (vs Dunhallow Town)", "market_not_supported"),
    ("Castlereach United/Dunhallow Town Over 2.5 corners -110", "market_not_supported"),
    ("Castlereach United/Dunhallow Town Over 4.5 cards -110", "market_not_supported"),
    ("Port Sable Lanterns alt spread +5.5 +200 vs Emberton Cinders", "market_not_supported"),
    ("Port Sable Lanterns alternate +5.5 +200 vs Emberton Cinders", "market_not_supported"),
    ("Sunhaven Skylarks ML -119 (vs Marrow Point Beacons) live", "market_not_supported"),
    # Words the grammar has never seen, on a line that names a team.
    ("Castlereach United to qualify -250 (vs Dunhallow Town)", "unparsed"),
    ("Frostholm Glaciers ML -127 (vs Stonewick Gantries) NOT", "unparsed"),
    ("Frostholm Glaciers +1.5 -127 (vs Stonewick Gantries) puck line", "unparsed"),
    ("Draw: Castlereach United vs Dunhallow Town +250 maybe", "unparsed"),
    # Contradictory market words.
    ("Port Sable Lanterns +5.5 -110 vs Emberton Cinders ML", "unparsed"),
    ("Castlereach United/Dunhallow Town ML Over 2.5 -110", "unparsed"),
    # A team named twice, or a second team not written as the opponent.
    ("Frostholm Glaciers ML -127 (vs Stonewick Gantries) Stonewick Gantries", "unparsed"),
    ("Frostholm Glaciers ML -127 vs Frostholm Glaciers", "unparsed"),
    ("Frostholm Glaciers -127 Stonewick Gantries", "unparsed"),
    # F01 review, round 2: a draw word beside a team marked as the pick (a moneyline word,
    # a price between the teams, or the second team in parentheses).
    ("Brightwater Rovers ML +150 vs Dunhallow Town draw", "unparsed"),
    ("Brightwater Rovers +150 (vs Dunhallow Town) draw", "unparsed"),
    ("Brightwater Rovers -110 vs Dunhallow Town tie", "unparsed"),
    # A draw word written twice (halftime/fulltime) or joined to a team by "/" (double
    # chance).
    ("Castlereach United vs Dunhallow Town Draw/Draw +425", "unparsed"),
    ("Castlereach United vs Dunhallow Town Draw Draw +425", "unparsed"),
    ("Castlereach United/Draw (vs Dunhallow Town) +105", "unparsed"),
    ("Draw/Castlereach United (vs Dunhallow Town) +105", "unparsed"),
    # A total beside a team marked as the pick may be that team's total, not the game's.
    ("Brightwater Rovers Over 2.5 -107 (vs Dunhallow Town)", "unparsed"),
    ("Brightwater Rovers o2.5 vs Dunhallow Town", "unparsed"),
    # "EV" may mean expected value, so it is not read as an even price.
    ("Sunhaven Skylarks EV +1.5 vs Marrow Point Beacons", "unparsed"),
]


@pytest.mark.parametrize(("text", "reason"), NOT_THE_MAIN_MARKET)
def test_a_line_that_is_not_the_main_market_is_never_priced_as_it(
    text: str, reason: str, world: Any
) -> None:
    (item,) = _resolve(text, world)
    assert (item.match, item.reason) == (None, reason)


def test_draw_is_the_draw_outcome_only_with_nothing_left_over(world: Any) -> None:
    for text in (
        "Draw: Castlereach United vs Dunhallow Town +250",
        "Castlereach United vs Dunhallow Town Draw +250",
        "Castlereach United vs Dunhallow Town tie +250",
        "Straight bet: Castlereach United v Dunhallow Town draw +250",
        "Draw +250 Castlereach United vs Dunhallow Town",
        "Castlereach United/Dunhallow Town draw +250",
    ):
        (item,) = _resolve(text, world)
        assert item.reason is None and item.match is not None, text
        assert (item.match.market, item.match.outcome_key) == ("moneyline", "draw"), text


#: Words a slip can hold that the grammar does not know: made up, or a market F01 does not
#: price. Each is put into every leg the oracle matches, in three places.
UNKNOWN_WORDS = ("zorblat", "corners", "overtime", "nil", "halves", "regulation", "win", "no")


def _insertions(text: str, word: str) -> list[str]:
    after_first_word = re.sub(r"^(\S+)", rf"\1 {word}", text, count=1)
    before_price = re.sub(r"(?<![\w.])([+\-\u2212]\d{3})", rf"{word} \1", text, count=1)
    return [f"{text} {word}", after_first_word, before_price]


def test_a_word_the_grammar_does_not_know_stops_every_matched_leg(world: Any) -> None:
    """The metamorphic form of Done-when line 2 for words: no leg the oracle prices keeps a
    price once a word the grammar does not know is added to it."""
    legs = _oracle_legs(world)
    assert len(legs) >= 25
    for slip_id, text, exact in legs:
        assert [_key(item) for item in _resolve(text, world)] == [exact], (slip_id, text)
        for word in UNKNOWN_WORDS:
            for changed in _insertions(text, word):
                if changed == text:
                    continue
                for item in _resolve(changed, world):
                    assert _key(item) is None, (slip_id, changed, item.reason)
                    assert item.reason in TEXT_REASONS, (slip_id, changed, item.reason)


def test_filler_words_are_passed_over(world: Any) -> None:
    (plain,) = _resolve("Brackwater Ferrymen -3.5 -110 vs Granite Falls Boulders", world)
    for text in (
        "Single: Brackwater Ferrymen -3.5 -110 vs Granite Falls Boulders",
        "Straight bet Brackwater Ferrymen -3.5 -110 versus Granite Falls Boulders",
        "Bet slip: Brackwater Ferrymen -3.5 -110 v. Granite Falls Boulders",
    ):
        (item,) = _resolve(text, world)
        assert _key(item) == _key(plain) and _key(item) is not None, text
        assert item.leg.leftover_words == [], text


# ----------------------------------------------------- rule 5: no symbol skipped
@pytest.mark.parametrize("mark", ["&", "*", "=", ">", "<", "%", "#", "~", "+", "\u2713", "!"])
def test_a_symbol_the_grammar_does_not_know_leaves_the_leg_unparsed(mark: str, world: Any) -> None:
    (plain,) = _resolve("Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)", world)
    assert _key(plain) is not None
    for text in (
        f"Sunhaven Skylarks ML -119 (vs Marrow Point Beacons) {mark}",
        f"Sunhaven Skylarks {mark} ML -119 (vs Marrow Point Beacons)",
    ):
        (item,) = _resolve(text, world)
        assert (item.match, item.reason) == (None, "unparsed"), text
        assert item.leg.leftover_marks == [mark], text


def test_the_allowed_symbols_change_nothing(world: Any) -> None:
    (plain,) = _resolve("Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)", world)
    for text in (
        "\u2022 Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)",
        "Sunhaven Skylarks - ML -119 [vs Marrow Point Beacons].",
        "Sunhaven Skylarks: ML, -119 | vs. Marrow Point Beacons",
    ):
        (item,) = _resolve(text, world)
        assert _key(item) == _key(plain), text
        assert item.leg.leftover_marks == [], text


# ------------------------------------------------------------- slip shapes
#: Lines that may be a leg: a misspelt team, a player OddVex does not know, a market word
#: on its own, a word the grammar has never seen, a future that starts like a payout line.
#: Before F01 review round 2 each was dropped into ``ignored_lines`` (or, for the one with
#: "odds", read as the parlay total), and the slip was priced without it.
MAYBE_A_LEG = [
    "Kai Doe anytime goal scorer",
    "Irnvale Anvls ML",
    "Stonewik Gantrys moneyline",
    "Zed Jokic triple double",
    "Zed Jokic triple double odds +300",
    "Moneyline",
    "Share",
]
SLIP_AROUND = (
    "Parlay (3 legs)\n"
    "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
    "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\n"
    "{line}\n"
    "Parlay odds +450\n"
    "To win $54.00"
)


@pytest.mark.parametrize("line", MAYBE_A_LEG)
def test_a_line_that_may_be_a_leg_is_never_dropped(line: str, world: Any) -> None:
    """Done-when line 1 for lines the grammar cannot read: the line is a leg answered with
    a reason, and, since its game cannot be worked out, no other leg is priced either."""
    text = SLIP_AROUND.format(line=line)
    slip = parse(text, world[0])
    assert [leg.text for leg in slip.legs][2] == line
    assert slip.ignored_lines == ["Parlay (3 legs)", "To win $54.00"]
    assert slip.totals == [450] and slip.leg_counts == [3]
    resolved = _resolve(text, world)
    assert resolved[2].match is None and resolved[2].reason in TEXT_REASONS, resolved[2]
    assert [_key(item) for item in resolved] == [None, None, None]


def test_a_future_that_starts_like_a_payout_line_is_a_leg(world: Any) -> None:
    text = SLIP_AROUND.format(line="To win the title: Ironvale Anvils +500")
    slip = parse(text, world[0])
    assert len(slip.legs) == 3 and slip.legs[2].prices == [500]
    resolved = _resolve(text, world)
    assert (resolved[2].match, resolved[2].reason) == (None, "market_not_supported")


def test_every_line_of_every_fixture_slip_is_kept_when_an_unread_line_is_added(
    world: Any,
) -> None:
    """Metamorphic form of Done-when line 1: whatever slip a line the grammar cannot read is
    added to, it becomes one more leg, answered with a reason, never an ignored line."""
    lexicon = world[0]
    checked = 0
    for slip in SLIPS:
        before = parse(slip["text"], lexicon)
        for line in MAYBE_A_LEG:
            after = parse(f"{slip['text']}\n{line}", lexicon)
            assert len(after.legs) == len(before.legs) + 1, (slip["id"], line)
            assert after.ignored_lines == before.ignored_lines, (slip["id"], line)
            assert after.totals == before.totals, (slip["id"], line)
            checked += 1
    assert checked == len(SLIPS) * len(MAYBE_A_LEG)


@pytest.mark.parametrize(
    ("line", "stated", "parlay"),
    [
        ("Bet slip", [], False),
        ("BET SLIP", [], False),
        ("Single", [], False),
        ("Straight Parlay", [], True),
        ("Same Game Parlay", [], True),
        ("Parlay (2 legs)", [2], True),
        ("3-leg parlay", [3], True),
        ("Parlay - 4 Legs", [4], True),
        ("2 picks", [2], True),
        ("To win $80.12", [], False),
        ("Cash out $9.50", [], False),
        ("Cash Out", [], False),
        ("Potential payout: $19.40", [], False),
        ("Payout $1,250.00", [], False),
        ("-----", [], False),
        ("\u2022", [], False),
    ],
)
def test_only_a_line_that_is_clearly_not_a_leg_is_ignored(
    line: str, stated: list[int], parlay: bool, world: Any
) -> None:
    slip = parse(f"{line}\nSunhaven Skylarks ML -119 (vs Marrow Point Beacons)", world[0])
    assert slip.ignored_lines == [line]
    assert len(slip.legs) == 1
    assert (slip.leg_counts, slip.parlay_stated) == (stated, parlay)


def test_headers_that_disagree_state_a_count_that_differs_from_the_legs(world: Any) -> None:
    legs = (
        "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)\n"
        "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)"
    )
    for headers in ("Parlay (2 legs)\n3-leg parlay", "3-leg parlay\nParlay (2 legs)"):
        slip = parse(f"{headers}\n{legs}", world[0])
        assert len(slip.legs) == 2 and slip.stated_legs == 3, headers


def test_a_parlay_total_line_holds_only_parlay_words_and_one_price(world: Any) -> None:
    lexicon = world[0]
    leg = "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)"
    for line in ("Parlay odds +600", "Parlay +450", "Total odds: +264", "SGP odds -110"):
        slip = parse(f"{leg}\n{line}", lexicon)
        assert len(slip.legs) == 1 and len(slip.totals) == 1 and slip.parlay_stated, line
    for line in (
        "Zed Jokic triple double odds +300",
        "Parlay (3 legs) +450",
        "Odds +450 ML",
        "Parlay odds +600 live",
        "Parlay odds +600 bet",
        "Parlay odds +600 over",
    ):
        slip = parse(f"{leg}\n{line}", lexicon)
        assert len(slip.legs) == 2 and slip.totals == [], line


def test_a_multi_line_slip_reads_fields_and_ignores_the_rest(world: Any) -> None:
    lexicon = world[0]
    slip = parse(
        "Parlay (2 legs)\n"
        "  Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)  \n"
        "\n"
        "Stonewick Gantries ML -151 (vs Kettle Harbor Tinkers)\n"
        "Parlay odds +250\n"
        "Stake: $25.00\n"
        "To win $62.50\n"
        "Book: Northline",
        lexicon,
    )
    assert [leg.position for leg in slip.legs] == [0, 1]
    assert str(slip.stake) == "25.00"
    assert slip.sportsbook_key == "northline"
    assert slip.offered_rule == "slip_total" and slip.offered_total == 250
    assert slip.ignored_lines == ["Parlay (2 legs)", "To win $62.50"]
    assert (slip.leg_counts, slip.stated_legs, slip.parlay_stated) == ([2], 2, True)


def test_slip_limits_are_refused_as_a_whole(world: Any) -> None:
    lexicon = world[0]
    leg = "Sunhaven Skylarks ML -119 (vs Marrow Point Beacons)"
    with pytest.raises(SlipRefused) as caught:
        parse("\n".join([leg] * (MAX_LINES + 1)), lexicon)
    assert caught.value.code == "slip_too_long"
    with pytest.raises(SlipRefused) as caught:
        parse("x" * (MAX_LINE_CHARS + 1), lexicon)
    assert caught.value.code == "slip_too_long"
    with pytest.raises(SlipRefused) as caught:
        parse("\n".join([leg] * (MAX_LEGS + 1)), lexicon)
    assert caught.value.code == "too_many_legs"
    # No line looks like a bet at all: nothing to answer, and no daily check is used.
    for text in ("hello\nworld", "Bet slip\nTo win $10.00\n----"):
        with pytest.raises(SlipRefused) as caught:
            parse(text, lexicon)
        assert caught.value.code == "no_legs_found", text


def test_a_4000_character_non_ascii_slip_is_read_quickly_and_matches_nothing(
    world: Any,
) -> None:
    """The longest slip the API takes, in characters outside ASCII (some stored in four
    bytes), is read line by line in linear time; it names no team, so no leg is matched."""
    line = ("Ørnene Ålesund \U0001d4e7\U0001d4e8 Ünïcødé \u2013110 " * 7)[:MAX_LINE_CHARS]
    text = "\n".join([line] * 20)[:MAX_TEXT_CHARS]
    assert len(text) == MAX_TEXT_CHARS
    started = time.perf_counter()
    resolved = _resolve(text, world)
    elapsed = time.perf_counter() - started
    assert len(resolved) == 20
    assert all(item.match is None and item.reason is not None for item in resolved)
    assert elapsed < 2.0, elapsed


# ------------------------------------------------------------- metamorphic
def _drop_sign(text: str) -> str:
    return re.sub(r"(?<![\w.])[+\-\u2212](?=\d)", "", text, count=1)


def _true_minus(text: str) -> str:
    return re.sub(r"(?<![\w.])-(?=\d)", "\u2212", text)


def _quarter_line(text: str) -> str:
    return re.sub(r"(\d)\.5(?!\d)", r"\1.25", text, count=1) if ".5" in text else text + " 2.75"


def _drop_opponent(text: str) -> str:
    if "/" in text:
        return re.sub(r"/[^/]*?(?= (?:over|under|o|u) ?\d)", "", text, count=1, flags=re.I)
    return re.sub(r"\s*\(?(?:vs\.?|v|versus|at|@) [^)]*\)?", "", text, count=1, flags=re.I)


def _split_two_lines(text: str) -> str:
    match = re.search(r" (?=[+\-\u2212]?\d|ml\b|over\b|under\b)", text, flags=re.I)
    return text if match is None else text[: match.start()] + "\n" + text[match.end() :]


def _add_third_team(text: str) -> str:
    extra = "Northgate Gales" if "Northgate" not in text else "Sunhaven Skylarks"
    return f"{text} {extra}"


MUTATIONS: dict[str, Callable[[str], str]] = {
    "drop a sign": _drop_sign,
    "true minus": _true_minus,
    "quarter line": _quarter_line,
    "drop the opponent": _drop_opponent,
    "split onto two lines": _split_two_lines,
    "add a third team": _add_third_team,
}


def _oracle_legs(world: Any) -> list[tuple[str, str, tuple[Any, ...]]]:
    """Every leg the oracle matches on the current board (not same-game: that depends on
    the other legs), with its line of text."""
    lexicon = world[0]
    found = []
    for slip in SLIPS:
        if slip.get("placed_at"):
            continue
        legs = parse(slip["text"], lexicon).legs
        for leg, oracle in zip(legs, slip["expect"]["legs"], strict=True):
            exact = oracle_match(oracle)
            if exact is not None and oracle["reason"] != "same_game":
                found.append((slip["id"], leg.text, exact))
    return found


def test_a_doubtful_leg_keeps_the_oracle_match_or_is_not_matched(world: Any) -> None:
    legs = _oracle_legs(world)
    assert len(legs) >= 25
    kept: dict[str, int] = dict.fromkeys(MUTATIONS, 0)
    refused: dict[str, int] = dict.fromkeys(MUTATIONS, 0)
    for slip_id, text, exact in legs:
        assert [_key(item) for item in _resolve(text, world)] == [exact], (slip_id, text)
        for name, mutate in MUTATIONS.items():
            changed = mutate(text)
            for item in _resolve(changed, world):
                key = _key(item)
                assert key is None or key == exact, (slip_id, name, changed, key)
                if key is None:
                    refused[name] += 1
                else:
                    kept[name] += 1
    # Neither side is empty: the check cannot pass by refusing everything, and every
    # mutation that removes information is refused at least once.
    assert kept["true minus"] == len(legs), kept
    for name in ("drop a sign", "quarter line", "drop the opponent", "add a third team"):
        assert refused[name] > 0, (name, refused)
    assert refused["split onto two lines"] > 0


def test_text_reasons_do_not_read_the_candidates(world: Any) -> None:
    """A leg refused on its text is refused before any event is looked at."""
    lexicon = world[0]
    (leg,) = parse("Port Sable Lanterns 5.5 -110 vs Emberton Cinders", lexicon).legs
    assert text_reason(leg) == "unparsed"
    empty = Candidates([], frozenset(), "event_finished")
    assert match_leg(leg, lexicon, empty, {}).reason == "unparsed"
