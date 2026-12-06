"""Resolving a read leg to one event, market, outcome and line (F01), conservatively.

Any doubt gives a named reason instead of a match, and a leg that is not matched never
reaches a market read (:mod:`.pricing` takes only a :class:`Match`).

**Which events count.** A leg is matched only when exactly one event of the *ambiguity
set* has every team the leg names. The ambiguity set is the provider's whole listing,
whatever the status (games that finished, are live, or start days from now), so a team
that has played recently, or plays twice soon, is never matched to "the" game by a guess.
On the archive path the set is the events of the covering capture R plus the provider's
listing, and only R's events may be matched (:class:`Candidates`).

**Reasons, in order** (the first that applies is the leg's reason): ``two_prices``,
``market_not_supported``, ``ambiguous_team``, ``unparsed``, ``needs_both_teams``,
``no_team_found``, ``no_market``, ``no_selection`` (also for one team written as the
opponent, as in ``+5.5 -110 vs Emberton Cinders``); then, only for the rest,
``no_event_found``, ``ambiguous_event``, ``market_not_offered``, and ``event_finished``
(current path) or ``not_captured`` (archive path: the one event is not in R).

**What makes a leg ``unparsed``** besides a stray number: a word or a symbol the grammar
does not know on a line that names a team (parser rules 4 and 5), a moneyline word next to
a spread or a total, a draw word next to a spread, a total or a moneyline word, written
twice or joined to a word by a mark (``Draw/Draw``, ``United/Draw``, ``United-Draw``), a
team named twice, a
second team that is not written as the opponent (after ``vs``, ``v``, ``versus``, ``at``,
``@`` or ``/``, or in parentheses), and, for the two markets of the whole game (the draw
and the game total), a line that marks one team as the pick (a token between the teams,
the draw word among them, or only the second team in parentheses): ``Rovers ML +150 vs Town
draw``, ``United Draw vs Town +105`` or ``Rovers Over 2.5 -107 (vs Town)`` may be a
different bet, so it is not priced as the Draw or the game total.

**The same-game gate** (:func:`same_game`) runs after matching: a matched leg whose game is
one of another leg's possible games is ``same_game``; and when another leg's game cannot be
worked out at all (it names no team and no known player), every matched leg is
``same_game_unknown``, since it could share that game.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from ..providers import Event, League
from .parser import LegLine, Lexicon

#: Reasons decided from the slip text alone.
TEXT_REASONS = (
    "two_prices",
    "market_not_supported",
    "ambiguous_team",
    "unparsed",
    "needs_both_teams",
    "no_team_found",
    "no_market",
    "no_selection",
)
#: Reasons decided against the candidate events.
EVENT_REASONS = (
    "no_event_found",
    "ambiguous_event",
    "market_not_offered",
    "event_finished",
)
#: Every reason the matcher gives; the Done-when test calls these the uncertain matches.
MATCH_REASONS = (*TEXT_REASONS, *EVENT_REASONS)
#: A word that names the opponent: a team right after it is not the selection.
_OPPONENT_BEFORE = re.compile(r"(?:(?<!\w)(?:vs|v|versus|at)\.?|@) ?$")
#: What may stand right before a second team: an opponent word or the ``/`` of ``A/B``.
_SECOND_TEAM_BEFORE = re.compile(r"(?:(?<!\w)(?:vs|v|versus|at)\.?|@|/) ?\(? ?$")
#: Reasons that make a leg unreadable for ``log_draft``.
UNREADABLE = frozenset({"unparsed", "no_team_found", "two_prices", "no_market"})


@dataclass(frozen=True)
class Match:
    event_id: str
    league: str
    event_label: str
    start_time: datetime
    market: str
    outcome_key: str
    line: float | None
    selection: str


@dataclass(frozen=True)
class Unmatched:
    reason: str


@dataclass(frozen=True)
class Resolved:
    """One leg after matching: its match or its reason, and its possible games (the ids of
    the events it could be from, for the same-game gate). ``game_known`` is false for a leg
    that names no team and no known player: its game cannot be worked out, so it may be
    any game."""

    leg: LegLine
    match: Match | None
    reason: str | None
    games: frozenset[str] = field(default_factory=frozenset)
    game_known: bool = True


@dataclass(frozen=True)
class Candidates:
    """The ambiguity set (every event a named team could mean) and which of them can be
    matched. ``outside_reason`` is the reason of a leg whose one event is not matchable."""

    events: Sequence[Event]
    matchable: frozenset[str]
    outside_reason: str

    @classmethod
    def current(cls, listing: Iterable[Event]) -> Candidates:
        events = list(listing)
        return cls(
            events,
            frozenset(e.id for e in events if e.status != "final"),
            "event_finished",
        )

    @classmethod
    def archive(cls, captured: Iterable[Event], listing: Iterable[Event]) -> Candidates:
        """R's events (as captured) first, then every listed event R does not hold."""
        held = list(captured)
        ids = {e.id for e in held}
        events = held + [e for e in listing if e.id not in ids]
        return cls(events, frozenset(ids), "not_captured")


def _team_name(lexicon: Lexicon, team_id: str) -> str:
    team = lexicon.teams.get(team_id)
    return team.name if team is not None else team_id


def _distinct_teams(leg: LegLine) -> list[str]:
    """The named teams in order of first mention (only unambiguous aliases)."""
    found: list[str] = []
    for hit in leg.teams:
        if len(hit.team_ids) == 1:
            (team_id,) = hit.team_ids
            if team_id not in found:
                found.append(team_id)
    return found


def _market_of(leg: LegLine) -> str:
    if leg.totals:
        return "total"
    if leg.draw_word:
        return "draw"
    if leg.spreads:
        return "spread"
    return "moneyline"


#: The tokens that mark the team before them as the selection.
_SELECTION_TOKENS = ("price", "spread", "moneyline")


def _selection_marked(
    leg: LegLine, teams: list[str], kinds: Sequence[str] = _SELECTION_TOKENS
) -> bool:
    """With two teams named, whether the first named team is clearly the selection: a market
    token lies between the first span of each team, or only the second is in parentheses."""
    first = next(h for h in leg.teams if teams[0] in h.team_ids)
    second = next(h for h in leg.teams if teams[1] in h.team_ids)
    between = any(
        t.kind in kinds and first.end <= t.start and t.end <= second.start for t in leg.tokens
    )
    return between or (second.in_parens and not first.in_parens)


def _games_of(teams: Sequence[str], events: Sequence[Event]) -> frozenset[str]:
    """The events a leg naming ``teams`` could be from: those with every named team, or,
    for more than two teams, any event of any of them."""
    if not teams:
        return frozenset()
    if len(teams) > 2:
        return frozenset(e.id for e in events if {e.home_team_id, e.away_team_id} & set(teams))
    return frozenset(e.id for e in events if set(teams) <= {e.home_team_id, e.away_team_id})


def text_reason(leg: LegLine) -> str | None:
    """The first reason that the slip text alone gives, or ``None``."""
    if len(leg.prices) > 1:
        return "two_prices"
    if leg.unsupported or leg.players:
        return "market_not_supported"
    teams = _distinct_teams(leg)
    if any(len(h.team_ids) > 1 for h in leg.teams) or len(teams) > 2:
        return "ambiguous_team"
    if (
        leg.leftover_digit
        or ((leg.leftover_words or leg.leftover_marks) and teams)
        or leg.bare_total_word
        or len(leg.totals) > 1
        or len(leg.spreads) > 1
        or (leg.totals and leg.spreads)
        or (
            leg.draw_word
            and (
                leg.draw_count > 1
                or leg.draw_joined
                or leg.moneyline_word
                or leg.totals
                or leg.spreads
            )
        )
        or (leg.moneyline_word and (leg.totals or leg.spreads))
        or _team_repeated(leg)
        or (len(teams) == 2 and not _second_team_is_opponent(leg, teams))
    ):
        return "unparsed"
    market = _market_of(leg)
    if market in ("total", "draw"):
        if len(teams) < 2:
            return "needs_both_teams"
        # A market of the whole game: a line that marks one team as the pick is another bet.
        if _selection_marked(leg, teams, ("price", "spread", "moneyline", "total", "draw")):
            return "unparsed"
        return None
    if not teams:
        return "no_team_found"
    if market == "moneyline" and not leg.moneyline_word and not leg.prices:
        return "no_market"
    if len(teams) == 2 and not _selection_marked(leg, teams):
        return "no_selection"
    if len(teams) == 1 and _named_as_opponent(leg):
        return "no_selection"
    return None


def _team_repeated(leg: LegLine) -> bool:
    """Whether one team is named more than once on the line."""
    seen: set[str] = set()
    for hit in leg.teams:
        if hit.team_ids & seen:
            return True
        seen |= hit.team_ids
    return False


def _second_team_is_opponent(leg: LegLine, teams: list[str]) -> bool:
    """With two teams named, whether the second is written as the other side of the game:
    in parentheses, or right after ``vs``, ``v``, ``versus``, ``at``, ``@`` or ``/``."""
    second = next(h for h in leg.teams if teams[1] in h.team_ids)
    before = leg.folded.text[: second.start]
    return second.in_parens or _SECOND_TEAM_BEFORE.search(before) is not None


def _named_as_opponent(leg: LegLine) -> bool:
    """Whether the one team named is written as the opponent (in parentheses, or right
    after ``vs``, ``v``, ``at`` or ``@``), so the selection is not on the line."""
    hit = leg.teams[0]
    return hit.in_parens or _OPPONENT_BEFORE.search(leg.folded.text[: hit.start]) is not None


def possible_games(leg: LegLine, lexicon: Lexicon, events: Sequence[Event]) -> frozenset[str]:
    """The events an unmatched leg could be from: those with every team it names, else
    those of the named players' teams (any game of any of them, for more than two)."""
    teams = _distinct_teams(leg)
    for hit in leg.teams:
        if len(hit.team_ids) > 1:
            teams.extend(t for t in sorted(hit.team_ids) if t not in teams)
    if teams:
        return _games_of(teams, events)
    player_teams = sorted({lexicon.players[p].team_id for p in leg.players if p in lexicon.players})
    return _games_of(player_teams, events)


def game_known(leg: LegLine, lexicon: Lexicon) -> bool:
    """Whether the leg's game can be worked out at all: it names a team, or a player whose
    team is known. A leg with neither (a misspelt team, a player OddVex does not know) may be
    from any game."""
    return bool(leg.teams) or any(p in lexicon.players for p in leg.players)


def match_leg(
    leg: LegLine,
    lexicon: Lexicon,
    candidates: Candidates,
    leagues: Mapping[str, League],
) -> Resolved:
    reason = text_reason(leg)
    events = candidates.events
    if reason is not None:
        return Resolved(
            leg,
            None,
            reason,
            possible_games(leg, lexicon, events),
            game_known(leg, lexicon),
        )
    teams = _distinct_teams(leg)
    games = _games_of(teams, events)
    found = [e for e in events if e.id in games]
    if not found:
        return Resolved(leg, None, "no_event_found", games)
    if len(found) > 1:
        return Resolved(leg, None, "ambiguous_event", games)
    (event,) = found
    market = _market_of(leg)
    league = leagues.get(event.league)
    if market == "draw":
        if league is None or not league.has_draw or "moneyline" not in event.markets:
            return Resolved(leg, None, "market_not_offered", games)
    elif market not in event.markets:
        return Resolved(leg, None, "market_not_offered", games)
    if event.id not in candidates.matchable:
        return Resolved(leg, None, candidates.outside_reason, games)
    home = _team_name(lexicon, event.home_team_id)
    away = _team_name(lexicon, event.away_team_id)
    line: float | None = None
    if market == "total":
        side, line = leg.totals[0]
        outcome_key = side
        selection = f"{side.capitalize()} {_number(line)}"
        api_market = "total"
    elif market == "draw":
        outcome_key, selection, api_market = "draw", "Draw", "moneyline"
    else:
        team_id = teams[0]
        outcome_key = "home" if team_id == event.home_team_id else "away"
        name = home if outcome_key == "home" else away
        api_market = market
        if market == "spread":
            line = leg.spreads[0]
            selection = f"{name} {_signed(line)}"
        else:
            selection = name
    return Resolved(
        leg,
        Match(
            event_id=event.id,
            league=event.league,
            event_label=f"{away} at {home}",
            start_time=event.start_time,
            market=api_market,
            outcome_key=outcome_key,
            line=line,
            selection=selection,
        ),
        None,
        frozenset({event.id}),
    )


def _number(value: float) -> str:
    return f"{value:g}"


def _signed(value: float) -> str:
    return "pk" if value == 0 else f"{value:+g}"


def same_game(resolved: Sequence[Resolved]) -> list[Resolved]:
    """The same-game gate (until F26 stage 2): a matched leg whose event is one of another
    leg's possible games becomes ``same_game``; failing that, a matched leg in a slip where
    another leg's game cannot be worked out becomes ``same_game_unknown``. Either keeps its
    match, so the user sees which game it is, and no quotes are read for it."""
    out: list[Resolved] = []
    for i, item in enumerate(resolved):
        others = [other for j, other in enumerate(resolved) if j != i]
        reason: str | None = None
        if item.match is not None and item.reason is None:
            if any(item.match.event_id in other.games for other in others):
                reason = "same_game"
            elif any(not other.game_known for other in others):
                reason = "same_game_unknown"
        if reason is None:
            out.append(item)
        else:
            out.append(Resolved(item.leg, item.match, reason, item.games, item.game_known))
    return out
