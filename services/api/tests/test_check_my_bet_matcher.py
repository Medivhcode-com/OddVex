"""F01: the matcher's conservative rules on small hand-built worlds, and the precondition
the fixture oracle relies on (exactly one candidate event has every team a matched leg
names). Synthetic teams only."""

from __future__ import annotations

import ast
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from oddvex_api.checkbet import pricing
from oddvex_api.checkbet.matcher import (
    Candidates,
    Match,
    match_leg,
    possible_games,
    same_game,
)
from oddvex_api.checkbet.parser import Lexicon, TeamName, parse
from oddvex_api.checkbet.service import lexicon_of
from oddvex_api.providers import Event, League

from .check_my_bet_support import SLIPS, oracle_match
from .conftest import FROZEN_NOW
from .fakes import ControlledProvider

_PROV: dict[str, Any] = {"provider": "test", "provider_id": "t", "fetched_at": FROZEN_NOW}
LEAGUE = League(
    **_PROV,
    id="lg",
    key="lg",
    name="Test League",
    sport="basketball",
    has_draw=False,
    markets=["moneyline", "spread", "total"],
    prop_markets=[],
)
TEAMS = [
    # Two teams of one city: "Harrowgate" names either.
    TeamName("t1", "lg", "Harrowgate Owls", "Harrowgate", "Owls", "HGO"),
    TeamName("t2", "lg", "Harrowgate Moths", "Harrowgate", "Moths", "HGM"),
    TeamName("t3", "lg", "Quarry Bend Larks", "Quarry Bend", "Larks", "QBL"),
    TeamName("t4", "lg", "Saltmarsh Herons", "Saltmarsh", "Herons", "SMH"),
]


def _event(event_id: str, home: str, away: str, hours: float, status: str = "upcoming") -> Event:
    return Event(
        **_PROV,
        id=event_id,
        league="lg",
        home_team_id=home,
        away_team_id=away,
        start_time=FROZEN_NOW + timedelta(hours=hours),
        status=status,  # type: ignore[arg-type]
        markets=["moneyline", "spread", "total"],
    )


def _lexicon() -> Lexicon:
    return Lexicon(TEAMS, [], [("northline", "Northline")], ["lg"])


def _one(text: str, events: list[Event], candidates: Candidates | None = None) -> Any:
    lexicon = _lexicon()
    (leg,) = parse(text, lexicon).legs
    return match_leg(leg, lexicon, candidates or Candidates.current(events), {"lg": LEAGUE})


def test_an_alias_of_two_teams_matches_neither() -> None:
    events = [_event("e1", "t1", "t3", 2), _event("e2", "t2", "t4", 3)]
    item = _one("Harrowgate ML -120 (vs Quarry Bend Larks)", events)
    assert (item.match, item.reason) == (None, "ambiguous_team")
    # The possible games are every game of either team it could be (wider is the safe side
    # for the same-game check).
    assert item.games == frozenset({"e1", "e2"})
    assert _one("Harrowgate Owls ML -120 (vs Quarry Bend Larks)", events).match is not None


def test_a_team_with_two_listed_games_is_not_guessed() -> None:
    events = [_event("e1", "t3", "t4", 2), _event("e2", "t4", "t3", 26)]
    item = _one("Quarry Bend Larks ML -120", events)
    assert (item.match, item.reason) == (None, "ambiguous_event")
    assert item.games == frozenset({"e1", "e2"})
    # Naming the opponent does not help: both games have both teams.
    assert _one("Quarry Bend Larks ML -120 (vs Saltmarsh Herons)", events).reason == (
        "ambiguous_event"
    )


def test_a_finished_game_counts_for_ambiguity_but_is_never_matched() -> None:
    finished = _event("e0", "t3", "t4", -3, "final")
    upcoming = _event("e1", "t4", "t3", 20)
    assert _one("Quarry Bend Larks ML -120", [finished, upcoming]).reason == "ambiguous_event"
    assert _one("Quarry Bend Larks ML -120", [finished]).reason == "event_finished"


def test_on_the_archive_path_only_the_captured_events_are_matched() -> None:
    captured = [_event("e1", "t3", "t4", 2)]
    listing = [_event("e1", "t3", "t4", 2), _event("e2", "t1", "t2", 4)]
    candidates = Candidates.archive(captured, listing)
    assert _one("Quarry Bend Larks ML -120", [], candidates).match is not None
    item = _one("Harrowgate Owls ML -120", [], candidates)
    assert (item.match, item.reason) == (None, "not_captured")
    # A team R holds one game of while the listing holds another is ambiguous.
    later = Candidates.archive(captured, [*listing, _event("e3", "t4", "t3", 30)])
    assert _one("Quarry Bend Larks ML -120", [], later).reason == "ambiguous_event"


def test_same_game_uses_the_possible_games_of_unmatched_legs() -> None:
    lexicon = _lexicon()
    events = [_event("e1", "t3", "t4", 2), _event("e2", "t1", "t2", 4)]
    candidates = Candidates.current(events)
    slip = parse(
        "Quarry Bend Larks ML -120 (vs Saltmarsh Herons)\nSaltmarsh Herons first half -110",
        lexicon,
    )
    resolved = [match_leg(leg, lexicon, candidates, {"lg": LEAGUE}) for leg in slip.legs]
    assert resolved[0].match is not None and resolved[1].reason == "market_not_supported"
    assert possible_games(slip.legs[1], lexicon, events) == frozenset({"e1"})
    gated = same_game(resolved)
    assert gated[0].reason == "same_game" and gated[0].match is not None


@pytest.mark.parametrize(
    "unknown",
    [
        # A player OddVex does not know, and a misspelt team: neither names a game.
        "Corvin Ashdale over 20.5 points -110",
        "Quary Bend Larkz Over 220.5 -110",
        "Over 220.5 -110",
    ],
)
def test_a_leg_whose_game_is_unknown_stops_every_matched_leg(unknown: str) -> None:
    """Line 3 when the other leg's game cannot be worked out: the matched leg may share it,
    so it is not priced on its own (``same_game_unknown``) and keeps its match."""
    lexicon = _lexicon()
    events = [_event("e1", "t3", "t4", 2), _event("e2", "t1", "t2", 4)]
    candidates = Candidates.current(events)
    slip = parse(f"Quarry Bend Larks ML -120 (vs Saltmarsh Herons)\n{unknown}", lexicon)
    resolved = [match_leg(leg, lexicon, candidates, {"lg": LEAGUE}) for leg in slip.legs]
    assert resolved[0].match is not None and resolved[0].reason is None
    assert resolved[1].match is None and resolved[1].games == frozenset()
    assert not resolved[1].game_known
    gated = same_game(resolved)
    assert gated[0].reason == "same_game_unknown" and gated[0].match is not None
    assert gated[1].reason == resolved[1].reason
    # A leg naming a team whose game is simply not listed names a game: no gate.
    known = parse(
        "Quarry Bend Larks ML -120 (vs Saltmarsh Herons)\nHarrowgate Owls ML -110 (vs Herons)",
        lexicon,
    )
    items = same_game([match_leg(leg, lexicon, candidates, {"lg": LEAGUE}) for leg in known.legs])
    assert items[1].reason == "no_event_found" and items[1].game_known
    assert items[0].reason is None


def test_a_market_word_inside_a_team_name_is_part_of_the_name() -> None:
    """Rule 4 reads team and player names first: a team whose name holds a market word
    (``Live``, ``Draw``, ``Over``) is matched like any other."""
    teams = [
        TeamName("t5", "lg", "Live Oak Draw Riders", "Live Oak", "Draw Riders", "LOD"),
        TeamName("t6", "lg", "Overton Cards", "Overton", "Cards", "OVC"),
    ]
    lexicon = Lexicon(teams, [], [], ["lg"])
    events = [_event("e5", "t5", "t6", 2)]
    (leg,) = parse("Live Oak Draw Riders ML -120 (vs Overton Cards)", lexicon).legs
    item = match_leg(leg, lexicon, Candidates.current(events), {"lg": LEAGUE})
    assert item.reason is None and item.match is not None
    assert (item.match.market, item.match.outcome_key) == ("moneyline", "home")
    assert leg.leftover_words == [] and not leg.draw_word and not leg.unsupported


@pytest.fixture(scope="module")
def synthetic() -> tuple[Lexicon, list[Event]]:
    provider = ControlledProvider()
    return lexicon_of(provider), provider.list_events()


def test_each_fixture_match_has_exactly_one_candidate_with_every_named_team(
    synthetic: tuple[Lexicon, list[Event]],
) -> None:
    """The precondition of the oracle: for every leg it matches on the current board,
    exactly one listed event (finished, live or upcoming) has every team the leg names,
    and it is the oracle's event."""
    lexicon, events = synthetic
    checked = 0
    for slip in SLIPS:
        if slip.get("placed_at"):
            continue
        legs = parse(slip["text"], lexicon).legs
        for leg, oracle in zip(legs, slip["expect"]["legs"], strict=True):
            exact = oracle_match(oracle)
            if exact is None:
                continue
            named = {next(iter(hit.team_ids)) for hit in leg.teams if len(hit.team_ids) == 1}
            assert named, (slip["id"], leg.text)
            having = [e.id for e in events if named <= {e.home_team_id, e.away_team_id}]
            assert having == [exact[0]], (slip["id"], leg.text, having)
            checked += 1
    assert checked >= 30


#: Names that read prices or quotes from a provider, a board or the archive.
_QUOTE_READS = {"get_odds", "get_props", "quote_rows", "board_at", "read_quotes"}


def test_only_read_quotes_reads_quotes_and_it_takes_a_match() -> None:
    """The enforcing point of "no leg is priced on an uncertain match": inside ``checkbet``
    only :func:`pricing.read_quotes` calls a provider's ``get_odds``, the service reaches
    quotes only through it (with ``board_at`` for the archive), and its first parameter is
    a :class:`Match`, so an unmatched leg has nothing to pass."""
    package = Path(pricing.__file__).parent
    found: dict[str, set[str]] = {}
    for path in sorted(package.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            name = None
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in _QUOTE_READS:
                found.setdefault(path.name, set()).add(name)
    assert found == {"pricing.py": {"get_odds"}, "service.py": {"read_quotes", "board_at"}}
    assert pricing.read_quotes.__annotations__["match"] in ("Match", Match)


def test_the_lexicon_is_reused_while_the_names_are_unchanged() -> None:
    """Building the lexicon compiles every name into one expression; it is kept between
    requests, keyed by the names themselves, so a renamed team builds a new one."""
    first = ControlledProvider()
    assert lexicon_of(first) is lexicon_of(ControlledProvider())

    class Renamed(ControlledProvider):
        def list_teams(self) -> Any:
            teams = super().list_teams()
            return [teams[0].model_copy(update={"name": "Quillfeather Comets"}), *teams[1:]]

    renamed = lexicon_of(Renamed())
    assert renamed is not lexicon_of(first)
    assert "quillfeather comets" in renamed.aliases
    assert "quillfeather comets" not in lexicon_of(first).aliases
