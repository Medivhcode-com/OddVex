"""F13 resolver rules on hand-built catalogues: what the synthetic data cannot reach.

Everything here is invented: shared city names, a nickname equal to a player's surname,
an abbreviation equal to a vocabulary word, generational suffixes, a name with "\u00f8", a
provider key with no label, a player key the league does not list, and a stub league that
carries receiving yards, steals and fantasy score.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from oddvex_api.errors import ApiError
from oddvex_api.providers import SyntheticProvider
from oddvex_api.search import entities
from oddvex_api.search.resolver import MAX_CHOICES, Catalogue, Pins, resolve

from .search_support import Spy, event, league, pairs_are_distinct, player, run, team

NBA = league("nba", props=("points", "rebounds", "widgets"))
NFL = league(
    "nfl",
    props=("receiving_yards", "receptions", "rushing_yards", "steals", "fantasy_score"),
)
SOCCER = league("soccer", markets=("moneyline", "total"), props=("shots",), has_draw=True)

A1 = team("t_rv_hawks", "nba", "Riverton", "Hawks", "RVH")
A2 = team("t_rv_bears", "nfl", "Riverton", "Bears", "RVB")
B1 = team("t_ls_owls", "nba", "Lakeside", "Owls", "LSO")
B2 = team("t_ls_foxes", "nfl", "Lakeside", "Foxes", "LSF")
C = team("t_dun_marlowe", "nba", "Dunmore", "Marlowe", "DUN")
D = team("t_ksp_comets", "nba", "Kingsport", "Comets", "PTS")
E = team("t_mp_beacons", "nba", "Marrow Point", "Beacons", "MPB")
H = team("t_hv_gulls", "nba", "Havenford", "Gulls", "HVG")
K = team("t_qh_moths", "nba", "Quiet Hollow", "Moths", "QHM")
S = team("t_sx_sails", "soccer", "Saltcross", "Sails", "SXS")

PLAYERS = [
    player("p_dana", E, "Dana Marlowe", props=("points",)),
    player("p_bijan", A2, "Bijan Robinson", position="RB", props=("rushing_yards", "receptions")),
    player(
        "p_brian", B2, "Brian Robinson Jr.", position="RB", props=("rushing_yards", "receptions")
    ),
    player("p_kenneth", A2, "Kenneth Walker III", position="RB", props=("rushing_yards",)),
    player("p_erik", H, "Erik \u00d8lund", props=("points",)),
    player("p_ivo", E, "Ivo Lund", position="F", props=("points",)),
    player("p_nadia", K, "Nadia Stillwater", props=()),
    player("p_sol", S, "Sol Quirk", position="FW", props=("shots", "points")),
    player("p_wes", H, "Wes Widget", props=("widgets",)),
    player(
        "p_rhett",
        A2,
        "Rhett Receiver",
        position="WR",
        props=("receiving_yards", "receptions", "steals", "fantasy_score"),
    ),
    player("p_alan", E, "Alan Twin", position="G", jersey=7, props=("points",)),
    player("p_bert", E, "Bert Twin", position="G", jersey=8, props=("points",)),
]
TEAMS = [A1, A2, B1, B2, C, D, E, H, K, S]
EVENTS = [
    event("e_hawks_owls", A1, B1, hours=24),
    event("e_marlowe_gulls", C, H, hours=30),
    event("e_gulls_beacons", H, E, hours=48),
    event("e_moths_beacons", K, E, hours=50, markets=()),
    event("e_old", A1, B1, hours=-48, status="final"),
    event("e_foxes_bears", B2, A2, hours=26),
]


def world() -> Spy:
    return Spy(PLAYERS, TEAMS, [NBA, NFL, SOCCER], EVENTS)


def answer(q: str, pins: Pins | None = None) -> dict:  # type: ignore[type-arg]
    return run(world(), q, pins).model_dump(mode="json")


def ids(result: dict) -> list[str]:  # type: ignore[type-arg]
    out = []
    for choice in result["choices"]:
        refine = choice["refine"]
        out.append(refine["player_id"] or refine["event_id"] or refine["team_id"][-1])
    return out


# ------------------------------------------------------------------- teams
def test_a_city_of_two_teams_asks_which_and_the_choice_then_resolves() -> None:
    result = answer("riverton spread")
    assert (result["status"], result["reason"]) == ("choose", "entity")
    assert result["explanation"] == (
        "Riverton is the name of more than one team. They differ by league. Choose one."
    )
    assert [(c["label"], c["detail"]) for c in result["choices"]] == [
        ("Riverton Hawks", "NBA, Riverton"),
        ("Riverton Bears", "NFL, Riverton"),
    ]
    hawks = result["choices"][0]
    assert hawks["refine"] == {"player_id": None, "team_id": ["t_rv_hawks"], "event_id": None}
    assert hawks["target"]["href"] == "/app/games/e_hawks_owls?market=spread"
    followed = answer("riverton spread", Pins(team_id=("t_rv_hawks",)))
    assert followed["status"] == "resolved"
    assert followed["target"] == hawks["target"]


def test_two_shared_aliases_need_two_team_pins() -> None:
    first = answer("Riverton Lakeside spread")
    assert first["status"] == "choose" and ids(first) == ["t_rv_hawks", "t_rv_bears"]
    assert all(c["target"] is None for c in first["choices"])
    second = answer("Riverton Lakeside spread", Pins(team_id=("t_rv_hawks",)))
    assert second["status"] == "choose" and second["explanation"].startswith("Lakeside is")
    assert [c["refine"]["team_id"] for c in second["choices"]] == [
        ["t_rv_hawks", "t_ls_owls"],
        ["t_rv_hawks", "t_ls_foxes"],
    ]
    assert second["choices"][1]["target"] is None  # Hawks and Foxes have no game
    third = answer("Riverton Lakeside spread", Pins(team_id=("t_rv_hawks", "t_ls_owls")))
    assert third["status"] == "resolved"
    assert third["target"]["event"]["id"] == "e_hawks_owls"
    assert third["target"] == second["choices"][0]["target"]


def test_a_nickname_equal_to_a_players_surname_is_a_mixed_choice() -> None:
    result = answer("marlowe points")
    assert (result["status"], result["reason"]) == ("choose", "entity")
    assert result["explanation"] == "Marlowe is the name of a team and of a player. Choose one."
    assert result["recognised"][0] == {"text": "marlowe", "kind": "entity"}
    assert [(c["label"], c["detail"]) for c in result["choices"]] == [
        ("Dunmore Marlowe", "NBA, Dunmore"),
        ("Dana Marlowe", "Marrow Point Beacons, NBA, G"),
    ]
    team_choice, player_choice = result["choices"]
    assert team_choice["target"] is None
    assert player_choice["target"]["href"] == "/app/props/p_dana?market=points"
    as_team = answer("marlowe points", Pins(team_id=("t_dun_marlowe",)))
    assert (as_team["status"], as_team["reason"]) == ("not_carried", "team_total")
    as_player = answer("marlowe points", Pins(player_id="p_dana"))
    assert as_player["status"] == "resolved"


def test_an_abbreviation_equal_to_a_vocabulary_word_is_the_word() -> None:
    result = answer("Dana Marlowe PTS")
    assert result["status"] == "resolved" and result["target"]["market"] == "points"
    assert {"text": "pts", "kind": "market"} in result["recognised"]


def test_three_teams_are_too_many() -> None:
    result = answer("Hawks Owls Gulls spread")
    assert (result["status"], result["reason"]) == ("no_match", "too_many_teams")


def test_no_markets_is_said() -> None:
    nadia = answer("Nadia Stillwater")
    assert (nadia["status"], nadia["reason"]) == ("not_carried", "no_markets")
    assert nadia["explanation"] == "OddVex carries no markets for Nadia Stillwater right now."
    game = answer("Moths Beacons")
    assert (game["status"], game["reason"]) == ("not_carried", "no_markets")
    assert game["explanation"] == (
        "OddVex carries no markets for Quiet Hollow Moths at Marrow Point Beacons right now."
    )


def test_an_unlabelled_key_is_labelled_from_its_text_and_reached_by_it() -> None:
    result = answer("Wes Widget widgets")
    assert result["status"] == "resolved"
    assert result["target"]["market_label"] == "Widgets"
    assert result["explanation"] == "Wes Widget (Havenford Gulls, NBA): Widgets."


def test_a_player_key_the_league_does_not_list_is_not_carried_not_a_500() -> None:
    result = answer("Sol Quirk points")
    assert (result["status"], result["reason"]) == ("not_carried", "prop_not_carried")
    assert result["explanation"] == (
        "OddVex does not carry a Points market for Sol Quirk. Markets carried for this "
        "player: Shots."
    )
    choice = answer("Sol Quirk")
    assert [c["target"]["market"] for c in choice["choices"]] == ["shots"]


def test_league_words_narrow_and_can_empty_a_group() -> None:
    narrowed = answer("riverton nba spread")
    assert narrowed["status"] == "resolved"
    assert narrowed["target"]["event"]["id"] == "e_hawks_owls"
    emptied = answer("Gulls nfl spread")
    assert (emptied["status"], emptied["reason"]) == ("no_match", "not_in_league")
    assert emptied["explanation"] == "No team by that name plays in NFL."
    union = answer("riverton nba nfl spread")
    assert union["status"] == "choose" and ids(union) == ["t_rv_hawks", "t_rv_bears"]
    no_player = answer("Ivo Lund nfl points")
    assert no_player["explanation"] == "No player by that name plays in NFL."


def test_a_teams_city_and_nickname_together_are_one_group() -> None:
    result = answer("Gulls Havenford")
    assert (result["status"], result["reason"]) == ("choose", "event")
    assert result["explanation"].startswith("The Havenford Gulls have more than one game")
    assert ids(result) == ["e_marlowe_gulls", "e_gulls_beacons"]


def test_a_group_that_is_a_superset_of_a_named_team_is_dropped() -> None:
    result = answer("Hawks Riverton spread")
    assert result["status"] == "resolved"
    assert result["target"]["event"]["id"] == "e_hawks_owls"


NFL_GIANTS = team("t_ny_giants", "nfl", "New York", "Giants", "NYG")
NFL_JETS = team("t_ny_jets", "nfl", "New York", "Jets", "NYJ")
NFL_COWBOYS = team("t_dal_cowboys", "nfl", "Dallas", "Cowboys", "DAL")
NEW_YORK = [NFL_GIANTS, NFL_JETS, NFL_COWBOYS]
GIANTS_AT_COWBOYS = event("e_giants_cowboys", NFL_GIANTS, NFL_COWBOYS, hours=72)
JETS_AT_GIANTS = event("e_jets_giants", NFL_JETS, NFL_GIANTS, hours=96)


def new_york(*events: object) -> Spy:
    return Spy([], NEW_YORK, [NFL], list(events))  # type: ignore[arg-type]


def test_an_opponent_city_shared_with_the_named_team_means_the_other_team() -> None:
    # "New York" after "vs" cannot be the Giants themselves: it is the Jets, and the
    # Giants' only game (at Dallas) is never opened.
    for q in (
        "Giants vs New York spread",
        "Giants at New York spread",
        "New York vs Giants spread",
    ):
        result = run(new_york(GIANTS_AT_COWBOYS), q).model_dump(mode="json")
        assert (result["status"], result["reason"]) == ("no_match", "no_game"), (q, result)
        assert result["target"] is None and result["choices"] == []
        assert "New York Jets" in result["explanation"]
    derby = run(new_york(GIANTS_AT_COWBOYS, JETS_AT_GIANTS), "Giants vs New York spread")
    assert derby.status == "resolved" and derby.target is not None
    assert derby.target.event is not None and derby.target.event.id == "e_jets_giants"


def test_a_team_named_as_its_own_opponent_opens_nothing() -> None:
    for q in ("Giants vs Giants spread", "NYG at New York Giants spread"):
        result = run(new_york(GIANTS_AT_COWBOYS), q).model_dump(mode="json")
        assert (result["status"], result["reason"]) == ("no_match", "no_game"), (q, result)
        assert result["explanation"] == (
            "The New York Giants cannot be their own opponent. Name two different teams."
        )


def test_an_opponent_city_of_two_teams_in_another_league_is_not_dropped() -> None:
    # The test world: "Riverton" is the Hawks (NBA) and the Bears (NFL). The Hawks' only
    # game is against Lakeside, which these phrases never name.
    hawks, bears = "Riverton Hawks", "Riverton Bears"
    for q, first, second in (
        ("Hawks vs Riverton spread", hawks, bears),
        ("Hawks at Riverton moneyline", hawks, bears),
        ("Riverton vs Hawks spread", bears, hawks),
    ):
        result = answer(q)
        assert (result["status"], result["reason"]) == ("no_match", "no_game"), (q, result)
        assert result["explanation"] == (
            f"{first} and {second} have no game coming up in the next few days."
        )


def test_an_opponent_city_of_two_teams_in_the_same_league_asks_which() -> None:
    rams = team("t_rv_rams", "nba", "Riverton", "Rams", "RVR")
    spy = Spy(
        PLAYERS, [*TEAMS, rams], [NBA, NFL, SOCCER], [*EVENTS, event("e_rams_hawks", rams, A1)]
    )
    result = run(spy, "Hawks vs Riverton spread").model_dump(mode="json")
    assert (result["status"], result["reason"]) == ("choose", "entity"), result
    assert [(c["label"], c["detail"]) for c in result["choices"]] == [
        ("Riverton Rams", "NBA, Riverton"),
        ("Riverton Bears", "NFL, Riverton"),
    ]
    assert result["choices"][0]["target"]["event"]["id"] == "e_rams_hawks"
    assert result["choices"][1]["target"] is None
    followed = run(spy, "Hawks vs Riverton spread", Pins(team_id=("t_rv_rams",)))
    assert followed.status == "resolved" and followed.target is not None
    assert followed.target.event is not None and followed.target.event.id == "e_rams_hawks"


def test_a_city_of_the_named_team_and_another_team_of_its_league_asks_which() -> None:
    # No opponent word: "Giants New York" may name the Giants twice or the Giants and the
    # Jets. It asks; each choice settles the game.
    spy = new_york(GIANTS_AT_COWBOYS, JETS_AT_GIANTS)
    result = run(spy, "Giants New York spread").model_dump(mode="json")
    assert (result["status"], result["reason"]) == ("choose", "entity"), result
    assert [c["refine"]["team_id"] for c in result["choices"]] == [["t_ny_giants"], ["t_ny_jets"]]
    giants, jets = result["choices"]
    assert giants["target"] is None  # two Giants games: the next answer asks which
    assert jets["target"]["event"]["id"] == "e_jets_giants"
    as_giants = run(spy, "Giants New York spread", Pins(team_id=("t_ny_giants",)))
    assert (as_giants.status, as_giants.reason) == ("choose", "event")


def test_a_lone_team_with_one_coming_game_opens_it_and_with_two_asks() -> None:
    one = run(new_york(GIANTS_AT_COWBOYS), "Cowboys spread")
    assert (one.status, one.reason) == ("resolved", "event_market")
    assert one.target is not None and one.target.href == "/app/games/e_giants_cowboys?market=spread"
    two = run(new_york(GIANTS_AT_COWBOYS, JETS_AT_GIANTS), "Giants spread")
    assert (two.status, two.reason) == ("choose", "event")
    assert [c.refine.event_id for c in two.choices] == ["e_giants_cowboys", "e_jets_giants"]


def test_a_league_or_number_after_vs_keeps_the_team_the_opponent() -> None:
    provider = SyntheticProvider(
        seed=20260101, clock=lambda: datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    )
    catalogue = Catalogue(
        provider.list_players, provider.list_teams, provider.list_leagues, provider.list_events
    )
    today = datetime(2026, 3, 14, tzinfo=UTC).date()

    def ask(q: str) -> dict:  # type: ignore[type-arg]
        return resolve(q, Pins(), catalogue, today).model_dump(mode="json")

    reference = ask("Tidewell vs Tides NBA points")
    assert (reference["status"], reference["reason"]) == ("choose", "entity")
    assert len(reference["choices"]) == 3
    assert reference["explanation"].endswith(
        "A team named after vs, at or against is read as the opponent and is not used to find "
        "the player."
    )
    for q in (
        "Tidewell vs NBA Tides points",
        "Tidewell points against NBA's Tides",
        "Tidewell points vs the NBA Tides",
    ):
        result = ask(q)
        assert (result["status"], result["reason"]) == ("choose", "entity"), (q, result)
        assert result["choices"] == reference["choices"], q
        assert result["explanation"] == reference["explanation"], q
    numbered = ask("Tidewell vs NBA 2 Tides points")
    assert numbered["choices"] == reference["choices"]
    # A team after a player or a market word is no longer the opponent. With a team on each
    # side, both are used: the Anvils and the Tides each have a Tidewell, so it asks.
    own = ask("Tidewell vs Anvils points Tides")
    assert (own["status"], own["reason"]) == ("choose", "entity"), own
    assert [c["refine"]["player_id"] for c in own["choices"]] == ["plr_nba_hct_1", "plr_nba_irv_4"]
    # An opponent word reaches every team after it, not only the first.
    every_team = ask("Tidewell points vs Tides Harbor City")
    assert every_team["choices"] == ask("Tidewell points vs Tides")["choices"]
    # A player name ends the opponent reading: the Tides after it narrow the players.
    after_player = ask("vs Tidewell Tides points")
    assert after_player["status"] == "resolved", after_player
    assert after_player["target"]["player"]["id"] == "plr_nba_hct_1"


def synthetic_answer(q: str, pins: Pins | None = None) -> dict:  # type: ignore[type-arg]
    provider = SyntheticProvider(
        seed=20260101, clock=lambda: datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    )
    catalogue = Catalogue(
        provider.list_players, provider.list_teams, provider.list_leagues, provider.list_events
    )
    today = datetime(2026, 3, 14, tzinfo=UTC).date()
    return resolve(q, pins or Pins(), catalogue, today).model_dump(mode="json")


def test_a_matchup_then_a_shared_surname_asks_between_both_teams() -> None:
    # Evander Tidewell (Harbor City Tides) and Cormac Tidewell (Ironvale Anvils) both play in
    # the matchup the phrase names: word order never picks one of them.
    for q in (
        "Anvils vs Tides Tidewell points",
        "Anvils at Tides Tidewell points",
        "Tides vs Anvils Tidewell points",
        "Ironvale vs Harbor City Tidewell points",
        "Tidewell points Anvils vs Tides",
        "Tidewell Anvils against Tides points",
    ):
        result = synthetic_answer(q)
        assert (result["status"], result["reason"]) == ("choose", "entity"), (q, result)
        assert result["target"] is None
        assert [c["refine"]["player_id"] for c in result["choices"]] == [
            "plr_nba_hct_1",
            "plr_nba_irv_4",
        ], q
        assert result["explanation"].endswith(
            "A search that names a team on each side of vs, at or against finds players on "
            "either team."
        ), q
        assert "is not used to find the player" not in result["explanation"], q
    # One side only still narrows (own team) or does not (opponent).
    own = synthetic_answer("Tidewell Anvils points")
    assert own["status"] == "resolved" and own["target"]["player"]["id"] == "plr_nba_irv_4"
    assert len(synthetic_answer("Tidewell vs Anvils points")["choices"]) == 8
    # No Tidewell on either team: the sentence names both.
    nobody = synthetic_answer("Tidewell Cinders vs Herons points")
    assert (nobody["status"], nobody["reason"]) == ("no_match", "no_player_on_team"), nobody
    assert nobody["explanation"].startswith(
        "No player by that name plays for the Emberton Cinders or the Larkspur Bay Herons."
    )


NBA_KNICKS = team("t_ny_knicks", "nba", "New York", "Knicks", "NYK")
GUS_GIANTS = player("p_gus_giants", NBA_KNICKS, "Gus Giants", props=("points",))


def mixed_new_york(*events: object) -> Spy:
    """New York is the Giants, the Jets and the Knicks; 'Giants' is also a Knicks player."""
    nfl = league("nfl", props=("receptions",))
    nba = league("nba", props=("points",))
    return Spy(
        [GUS_GIANTS],
        [*NEW_YORK, NBA_KNICKS],
        [nfl, nba],
        list(events),  # type: ignore[arg-type]
    )


def test_a_team_choice_for_a_name_that_is_also_a_player_is_used_for_that_name() -> None:
    # The pin chosen for the mixed word "Giants" is not used up on New York.
    spy = mixed_new_york(GIANTS_AT_COWBOYS, JETS_AT_GIANTS)
    first = run(spy, "Giants vs New York spread")
    assert first.explanation.startswith("Giants is the name of a team and of a player")
    assert [c.refine.team_id or [c.refine.player_id] for c in first.choices] == [
        ["t_ny_giants"],
        ["p_gus_giants"],
    ]
    second = run(spy, "Giants vs New York spread", Pins(team_id=("t_ny_giants",)))
    assert (second.status, second.reason) == ("choose", "entity"), second
    assert second.explanation.startswith("New York is the name of more than one team")
    assert [c.refine.team_id for c in second.choices] == [
        ["t_ny_giants", "t_ny_jets"],
        ["t_ny_giants", "t_ny_knicks"],
    ]
    jets = second.choices[0]
    assert jets.target is not None and jets.target.event is not None
    assert jets.target.event.id == "e_jets_giants"
    third = run(spy, "Giants vs New York spread", Pins(team_id=("t_ny_giants", "t_ny_jets")))
    assert third.status == "resolved" and third.target == jets.target

    # Without "vs", New York is asked about exactly as when no player is named Giants.
    spy = mixed_new_york(GIANTS_AT_COWBOYS)
    plain = Spy([], *spy.data[1:])
    expected = run(plain, "Giants New York spread")
    as_team = run(spy, "Giants New York spread", Pins(team_id=("t_ny_giants",)))
    assert (as_team.status, as_team.reason) == ("choose", "entity"), as_team
    assert as_team.explanation == expected.explanation
    assert [c.label for c in as_team.choices] == [c.label for c in expected.choices]
    assert [c.refine.team_id for c in as_team.choices] == [
        ["t_ny_giants", *c.refine.team_id] for c in expected.choices
    ]
    twice = run(spy, "Giants New York spread", Pins(team_id=("t_ny_giants", "t_ny_giants")))
    assert twice.status == "resolved" and twice.target is not None
    assert twice.target.href == "/app/games/e_giants_cowboys?market=spread"
    # The player choice for the mixed word leaves no team question behind.
    with pytest.raises(ApiError):
        run(spy, "Giants New York points", Pins(player_id="p_gus_giants", team_id=("t_ny_jets",)))


def test_a_team_against_a_city_none_of_whose_teams_it_plays_is_no_game() -> None:
    # New York after "vs" is the Giants or the Jets (the Knicks are taken out); neither has
    # a game with the Knicks, so there is nothing to choose.
    spy = mixed_new_york(GIANTS_AT_COWBOYS, JETS_AT_GIANTS)
    for q in ("Knicks vs New York spread", "New York at Knicks moneyline"):
        result = run(Spy([], *spy.data[1:]), q).model_dump(mode="json")
        assert (result["status"], result["reason"]) == ("no_match", "no_game"), (q, result)
        assert result["choices"] == [] and result["target"] is None
        assert result["explanation"] == (
            "The New York Knicks have no game against New York coming up in the next few days."
        )
    # When one of them has a game with the named team, every one is still offered.
    result = run(Spy([], *spy.data[1:]), "Cowboys vs New York spread")
    assert (result.status, result.reason) == ("choose", "entity"), result
    assert [c.refine.team_id for c in result.choices] == [
        ["t_ny_giants"],
        ["t_ny_jets"],
        ["t_ny_knicks"],
    ]


def test_overlapping_spans_keep_one_and_a_game_without_the_market_is_still_listed() -> None:
    result = answer("marrow point spread")
    assert result["recognised"] == [
        {"text": "marrow point", "kind": "team"},
        {"text": "spread", "kind": "market"},
    ]
    assert (result["status"], result["reason"]) == ("choose", "event")
    details = {c["refine"]["event_id"]: (c["detail"], c["target"]) for c in result["choices"]}
    assert details["e_moths_beacons"][0].endswith("no Spread market")
    assert details["e_moths_beacons"][1] is None
    assert details["e_gulls_beacons"][1]["market"] == "spread"
    lacking = answer("marrow point spread", Pins(event_id="e_moths_beacons"))
    assert (lacking["status"], lacking["reason"]) == ("not_carried", "market_not_offered")


# ------------------------------------------------------------------ players
def test_a_generational_suffix_is_not_the_surname() -> None:
    both = answer("Robinson rushing yards")
    assert both["status"] == "choose" and set(ids(both)) == {"p_bijan", "p_brian"}
    assert both["explanation"].startswith("More than one player is named Robinson.")
    brian = answer("Robinson Jr rushing yards")
    assert brian["status"] == "resolved" and brian["target"]["player"]["id"] == "p_brian"
    walker = answer("Walker rushing yards")
    assert walker["status"] == "resolved" and walker["target"]["player"]["id"] == "p_kenneth"
    stray = answer("jr receptions")
    assert (stray["status"], stray["reason"]) == ("unclear", "unrecognised_words")
    assert stray["unrecognised"] == ["jr"]


def test_a_possessive_reads_as_the_name() -> None:
    assert answer("Walker's rushing yards") == answer("Walker rushing yards")
    provider = SyntheticProvider(
        seed=20260101, clock=lambda: datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    )
    catalogue = Catalogue(
        provider.list_players, provider.list_teams, provider.list_leagues, provider.list_events
    )
    today = datetime(2026, 3, 14, tzinfo=UTC).date()
    possessive = resolve("Tidewell's points", Pins(), catalogue, today)
    assert possessive == resolve("Tidewell points", Pins(), catalogue, today)


def test_a_letter_of_another_alphabet_is_not_a_word_boundary() -> None:
    # The assistant's [a-z0-9] boundary would read "lund" inside "\u00f8lund".
    assert entities.word_in("lund", "\u00f8lund points")
    result = answer("\u00d8lund points")
    assert result["status"] == "resolved" and result["target"]["player"]["id"] == "p_erik"


def test_players_with_the_same_team_and_position_are_told_apart_by_number() -> None:
    result = answer("twin points")
    assert result["explanation"] == (
        "More than one player is named Twin. They have the same team and position; the "
        "shirt number tells them apart. Choose one."
    )
    assert [c["detail"] for c in result["choices"]] == [
        "Marrow Point Beacons, NBA, G, No. 7",
        "Marrow Point Beacons, NBA, G, No. 8",
    ]
    assert pairs_are_distinct(result)


def test_two_records_that_read_the_same_are_told_apart_by_id() -> None:
    twins = [
        player("p_quillon_a", E, "Cal Quillon", position="G", jersey=4, props=("points",)),
        player("p_quillon_b", E, "Cal Quillon", position="G", jersey=4, props=("points",)),
    ]
    result = run(Spy(twins, TEAMS, [NBA, NFL, SOCCER], EVENTS), "quillon points")
    details = [c.detail for c in result.choices]
    assert details == [
        "Marrow Point Beacons, NBA, G, No. 4",
        "Marrow Point Beacons, NBA, G, No. 4, id p_quillon_b",
    ]
    assert pairs_are_distinct(result.model_dump(mode="json"))


def test_a_league_that_carries_a_key_makes_its_words_reach_it() -> None:
    for q, key in (
        ("Rhett Receiver receiving yards", "receiving_yards"),
        ("Rhett Receiver rec yds", "receiving_yards"),
        ("Rhett Receiver steals", "steals"),
        ("Rhett Receiver fantasy score", "fantasy_score"),
    ):
        result = answer(q)
        assert result["status"] == "resolved", (q, result)
        assert result["target"]["market"] == key
    still = answer("Rhett Receiver first half points")
    assert (still["status"], still["reason"]) == ("not_carried", "part_of_game")


def test_a_player_phrase_and_pins_that_do_not_apply_are_refused() -> None:
    for q, pins in (
        ("Dana Marlowe points", Pins(event_id="e_gulls_beacons")),
        ("Gulls spread", Pins(team_id=("t_rv_hawks",))),
        ("Gulls spread", Pins(player_id="p_dana")),
        ("Gulls spread", Pins(event_id="e_old")),
    ):
        with pytest.raises(ApiError) as raised:
            answer(q, pins)
        assert raised.value.code == "invalid_choice"


# ------------------------------------------------------------------- bounds
def test_a_long_choice_is_cut_at_twenty_five_and_stays_small() -> None:
    many = [
        player(f"p_smithe_{n:02}", E if n % 2 else H, f"Given{n:02} Smithe", jersey=n)
        for n in range(30)
    ]
    spy = Spy(many, TEAMS, [NBA, NFL, SOCCER], EVENTS)
    result = run(spy, "smithe points")
    assert result.status == "choose" and result.truncated
    assert len(result.choices) == MAX_CHOICES
    assert result.explanation.endswith(
        "Not every match is listed. Add a first name, a team or a league to narrow it."
    )
    assert len(result.model_dump_json().encode()) < 24_000


def test_events_are_read_once_and_only_when_a_team_is_named() -> None:
    spy = world()
    run(spy, "Dana Marlowe points")
    assert "events" not in spy.calls
    spy = world()
    run(spy, "riverton spread")  # one read, shared by the choices' targets
    assert spy.calls.count("events") == 1


def test_the_phrase_is_not_kept_in_the_name_memo() -> None:
    from oddvex_api.search.text import normalise

    answer("Dana Marlowe points")  # warms the memo with the catalogue's names
    before = normalise.cache_info().currsize
    for q in ("Dana Marlowe pts", "DANA MARLOWE points over 8.5", "show me dana marlowe's points"):
        answer(q)
    assert normalise.cache_info().currsize == before


def test_targets_are_built_in_one_place() -> None:
    package = Path(__file__).parents[1] / "src" / "oddvex_api" / "search"
    found = []
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for call in ast.walk(node):
                    if (
                        isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Name)
                        and call.func.id == "SearchTargetOut"
                    ):
                        found.append((path.name, node.name))
    assert found and set(found) == {("resolver.py", "_target")}
