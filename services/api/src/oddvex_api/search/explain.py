"""The fixed sentences of market search.

The only text inserted into a template is catalogue text (names, cities, league labels,
market labels, start times), never the user's own words. Unrecognised words are returned
in their own list, which the clients show under a fixed label.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

EMPTY_QUERY = "Type a player or a team and a market."
QUERY_TOO_LONG = "Search reads up to 80 characters. Shorten it to a name and a market."
INVALID_CHOICE = "This choice is no longer available. Search again."

NUMBERS_NOT_USED = "Numbers in a search are not used."
OPPONENT_NOT_USED = (
    "A team named after vs, at or against is read as the opponent and is not used to find "
    "the player."
)
BOTH_SIDES_USED = (
    "A search that names a team on each side of vs, at or against finds players on either team."
)
GAME_TOTAL_NOTE = "This is the game total for both teams. OddVex does not carry team totals."
TRUNCATED = "Not every match is listed. Add a first name, a team or a league to narrow it."

PART_OF_GAME = (
    "OddVex does not carry markets for part of a game, such as halves, quarters, periods or "
    "innings. Search finds full-game markets only."
)
FUTURES = "OddVex does not carry futures or season-long markets."
ALTERNATE_LINES = "OddVex does not carry alternate lines. Each market is shown at its main line."
PARLAY = "Search finds single markets. OddVex does not carry parlay markets."
UNRECOGNISED = (
    "Some words were not recognised. Try a player's full or last name, or a team's name, city "
    "or abbreviation, and a market such as points or spread."
)
DATE_WORDS = (
    "Search does not read dates or days. Remove them; when a team has more than one game, you "
    "can choose the game."
)
CERTAINTY = "Search finds markets. It does not pick winners, and no result in sports is certain."
NO_ENTITY = (
    "No player or team was found. Search needs a player's full or last name, or a team's "
    "name, city or abbreviation (in capitals)."
)
TOO_MANY_TEAMS = "The search names more than two teams. Name one team, or the two teams in a game."
SEVERAL_MARKETS = "The search names more than one market. Choose one."


def join(items: Sequence[str], last: str = "and") -> str:
    """ "a", "a and b", "a, b and c"."""
    items = list(items)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} {last} {items[-1]}"


def article(word: str) -> str:
    """ "a" or "an" before a market label ("an Assists market")."""
    return "an" if word[:1].lower() in "aeiou" else "a"


def start_text(when: datetime) -> str:
    """ "Mon 16 Mar, 18:00 UTC". The profile has no time zone, so times are in UTC."""
    utc = when.astimezone(UTC)
    return f"{utc:%a} {utc.day} {utc:%b}, {utc:%H:%M} UTC"


def matchup(away: str, home: str) -> str:
    return f"{away} at {home}"


def resolved_player(player: str, team: str, league: str, label: str) -> str:
    return f"{player} ({team}, {league}): {label}."


def resolved_event(away: str, home: str, start: datetime, label: str) -> str:
    return f"{matchup(away, home)}, {start_text(start)}: {label}."


def team_total(teams: Sequence[str]) -> str:
    if len(teams) == 2:
        return (
            "OddVex does not carry team totals. For the game total of "
            f"{teams[0]} and {teams[1]}, add total."
        )
    return "OddVex does not carry team totals. For the game total, name both teams and add total."


def other_market(name: str) -> str:
    return f"OddVex does not carry {name} markets."


def prop_not_carried(label: str, player: str, carried: Sequence[str]) -> str:
    return (
        f"OddVex does not carry {article(label)} {label} market for {player}. "
        f"Markets carried for this player: {join(carried)}."
    )


def game_market_needs_team(label: str, team_named: bool) -> str:
    if team_named:
        return f"{label} is a game market. Remove the player's name to find the game."
    return f"{label} is a game market. Name a team to find it."


def prop_needs_player(label: str) -> str:
    return f"{label} is a player market. Name a player to find it."


def league_has_no_market(leagues: Sequence[str], label: str, draw: bool) -> str:
    if draw:
        return f"{join(leagues)} games here have no draw."
    return f"{join(leagues)} games here have no {label} market."


def event_has_no_market(away: str, home: str, label: str, carried: Sequence[str]) -> str:
    return (
        f"{matchup(away, home)} has no {label} market. "
        f"Markets carried for this game: {join(carried)}."
    )


def no_markets(entity: str) -> str:
    return f"OddVex carries no markets for {entity} right now."


def no_player_on_team(teams: Sequence[str]) -> str:
    return f"No player by that name plays for the {join(teams, 'or the')}."


def not_in_league(leagues: Sequence[str], players: bool) -> str:
    who = "player" if players else "team"
    return f"No {who} by that name plays in {join(leagues)}."


def no_game(teams: Sequence[str]) -> str:
    if len(teams) == 2:
        return f"{teams[0]} and {teams[1]} have no game coming up in the next few days."
    return f"The {teams[0]} have no game coming up in the next few days."


def no_game_against(team: str, alias: str) -> str:
    return f"The {team} have no game against {alias} coming up in the next few days."


def own_opponent(team: str) -> str:
    return f"The {team} cannot be their own opponent. Name two different teams."


def choose_players(surname: str | None, differences: Sequence[str]) -> str:
    lead = (
        f"More than one player is named {surname}."
        if surname is not None
        else "More than one player matches."
    )
    if not differences:
        return (
            f"{lead} They have the same team and position; the shirt number tells them "
            "apart. Choose one."
        )
    return f"{lead} They differ by {join(differences)}. Choose one."


def choose_teams(alias: str, differences: Sequence[str]) -> str:
    differ = join(differences) if differences else "name"
    return f"{alias} is the name of more than one team. They differ by {differ}. Choose one."


def choose_mixed(alias: str) -> str:
    return f"{alias} is the name of a team and of a player. Choose one."


def choose_event_one_team(team: str, opponents_differ: bool) -> str:
    differ = "opponent and start time" if opponents_differ else "start time"
    return f"The {team} have more than one game coming up. They differ by {differ}. Choose one."


def choose_event_two_teams(first: str, second: str) -> str:
    return (
        f"{first} and {second} play more than once in the next few days. The games differ by "
        "start time. Choose one."
    )


def choose_market(entity: str) -> str:
    return f"Choose a market. These are the markets OddVex carries for {entity}."
