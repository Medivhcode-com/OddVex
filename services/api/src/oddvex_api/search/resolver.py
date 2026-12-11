"""The market search resolver: the only producer of a search answer.

:func:`resolve` is pure. It reads the catalogue it is given (players, teams, leagues and,
only once a team is named, the events that are not final) and answers one of six
statuses. The rule that prevents a wrong silent match: the phrase is split into
recognised spans, a word that is none of them stops the search, and an answer is
``resolved`` only when every dimension (who, which game for a team, which market) has
exactly one candidate. Otherwise the first open dimension is offered as a choice. A
market word never narrows the players or the games; a team named only as the opponent
never narrows the players, and teams on both sides of an opponent word narrow them to
either team. There is no fuzzy, prefix or edit-distance matching, and nothing is
guessed ("the next game", "the usual market"). A team named after an opponent word is
never the team named before it.

The rules, in order, are those of the design note (section 2.5) and of
``docs/features/f13.md``; each is marked below.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property
from urllib.parse import quote

from ..assistant import safeguards
from ..errors import ApiError
from ..providers.base import EVENT_MARKETS, Event, League, Player, Team
from . import entities, explain
from .schemas import (
    SearchChoiceOut,
    SearchEventOut,
    SearchPlayerOut,
    SearchRefineOut,
    SearchResultOut,
    SearchSpanOut,
    SearchTargetOut,
)
from .text import SUFFIXES, normalise, normalise_phrase, surname_key, token_in, token_spans
from .vocabulary import (
    ALL_PHRASES,
    DATE_WORDS,
    FILLER,
    GAME_WORDS,
    NOT_CARRIED,
    OPPONENT_WORDS,
    PROP_WORDS,
    SCORE_UNITS,
    GameWord,
    NotCarried,
    league_label,
    market_label,
)

logger = logging.getLogger("oddvex.search")

#: Matching reads at most this many characters of the phrase's normal form.
MAX_MATCH_CHARACTERS = 80
#: The most choices one answer lists.
MAX_CHOICES = 25

_NUMBER = re.compile(r"^[ou]?[0-9]+(\.[0-9]+)?$")

#: Tie order of two spans of the same length (a mixed span competes as a player).
_KIND_ORDER = {
    "player": 0,
    "mixed": 0,
    "team": 1,
    "league": 2,
    "cprop": 3,
    "not_carried": 4,
    "game": 5,
    "prop": 6,
    "opponent": 7,
    "date": 8,
    "filler": 9,
}
_SHOWN_KIND = {
    "player": "player",
    "mixed": "entity",
    "team": "team",
    "league": "league",
    "cprop": "market",
    "prop": "market",
    "game": "market",
    "not_carried": "not_carried",
    "opponent": "opponent",
    "date": "date",
    "filler": "filler",
    "number": "number",
}


class Catalogue:
    """The provider's catalogue, read lazily: a support reply reads nothing, and the
    events are read at most once, only once a team is named."""

    def __init__(
        self,
        players: Callable[[], Sequence[Player]],
        teams: Callable[[], Sequence[Team]],
        leagues: Callable[[], Sequence[League]],
        events: Callable[[], Sequence[Event]],
    ) -> None:
        self._players = players
        self._teams = teams
        self._leagues = leagues
        self.events = events

    @cached_property
    def players(self) -> Sequence[Player]:
        return self._players()

    @cached_property
    def teams(self) -> Sequence[Team]:
        return self._teams()

    @cached_property
    def leagues(self) -> Sequence[League]:
        return self._leagues()


@dataclass(frozen=True)
class Pins:
    player_id: str | None = None
    team_id: tuple[str, ...] = ()
    event_id: str | None = None

    def out(self) -> SearchRefineOut:
        return SearchRefineOut(
            player_id=self.player_id, team_id=list(self.team_id), event_id=self.event_id
        )


def invalid_choice() -> ApiError:
    return ApiError(422, "invalid_choice", explain.INVALID_CHOICE)


@dataclass
class _Span:
    start: int
    end: int
    kind: str
    text: str
    players: tuple[Player, ...] = ()
    teams: tuple[Team, ...] = ()
    #: The catalogue text a team span matched (the alias shown in sentences).
    alias: str = ""
    #: A prop key (``cprop``, ``prop``), a :class:`GameWord`, a :class:`NotCarried` or a
    #: league key.
    value: object = None
    #: True when a player span came from a surname, not a full name.
    by_surname: bool = False

    @property
    def length(self) -> int:
        return self.end - self.start

    def overlaps(self, other: _Span) -> bool:
        return self.start < other.end and other.start < self.end


@dataclass
class _Group:
    """The teams one team span (or several naming the same teams) can mean."""

    teams: tuple[Team, ...]
    opponent: bool
    alias: str
    start: int

    def ids(self) -> frozenset[str]:
        return frozenset(t.id for t in self.teams)


@dataclass
class _Mixed:
    """A span that is both a player's surname and a team's alias, not yet chosen."""

    players: tuple[Player, ...]
    teams: tuple[Team, ...]
    opponent: bool
    alias: str
    start: int


@dataclass
class _Parsed:
    """What the phrase says, independent of the pins."""

    q: str
    catalogue: Catalogue
    spans: list[_Span]
    unrecognised: list[str]
    teams_by_id: dict[str, Team]
    leagues_by_key: dict[str, League]
    league_order: dict[str, int]
    _events: list[Event] | None = field(default=None)

    def events(self) -> list[Event]:
        if self._events is None:
            self._events = [e for e in self.catalogue.events() if e.status != "final"]
        return self._events

    # ------------------------------------------------------------ span views
    def kept(self, *kinds: str) -> list[_Span]:
        return [s for s in self.spans if s.kind in kinds]

    @property
    def has_numbers(self) -> bool:
        return any(s.kind == "number" for s in self.spans)

    @property
    def league_keys(self) -> list[str]:
        keys: list[str] = []
        for span in self.kept("league"):
            if str(span.value) not in keys:
                keys.append(str(span.value))
        return keys

    def team_name(self, team_id: str) -> str:
        team = self.teams_by_id.get(team_id)
        return team.name if team is not None else team_id

    def league_text(self, keys: Sequence[str]) -> list[str]:
        ordered = sorted(set(keys), key=lambda k: (self.league_order.get(k, 1_000), k))
        return [league_label(k) for k in ordered]


# ------------------------------------------------------------------ helpers
def carried_props(player: Player, league: League | None) -> list[str]:
    """The keys of ``player.prop_markets``, in player order, that the league also lists. A
    key the league does not list is not carried (never a 500)."""
    if league is None:
        return []
    allowed = set(league.prop_markets)
    return [key for key in player.prop_markets if key in allowed]


def _carried_keys(leagues: Sequence[League]) -> set[str]:
    keys: set[str] = set()
    for league in leagues:
        keys.update(league.prop_markets)
    return keys


def _carried_prop_words(carried: set[str]) -> dict[str, str]:
    """The prop words of this catalogue: a static word whose key some league carries, and
    for every carried key its own text ("receiving yards") unless a table already has it."""
    words: dict[str, str] = {}
    for phrase, key in PROP_WORDS.items():
        if key in carried:
            words[phrase] = key
    for phrase, entry in NOT_CARRIED.items():
        if entry.market is not None and entry.market in carried:
            words[phrase] = entry.market
    for key in sorted(carried):
        phrase = normalise(key.replace("_", " "))
        if phrase and phrase not in ALL_PHRASES and phrase not in words:
            words[phrase] = key
    return words


def _player_detail_parts(player: Player, parsed: _Parsed) -> tuple[str, str, str]:
    return (
        parsed.team_name(player.team_id),
        league_label(player.league),
        player.position,
    )


def _display_surname(player: Player) -> str:
    tokens = player.name.split()
    if len(tokens) > 1 and normalise(tokens[-1]) in SUFFIXES:
        tokens = tokens[:-1]
    return tokens[-1] if tokens else player.name


# ------------------------------------------------------------------- parsing
def _collect_spans(q: str, text: str, catalogue: Catalogue) -> list[_Span]:
    spans: list[_Span] = []

    # Players: full names first, else surnames (a generational suffix is ignored).
    matched = entities.find_players(
        catalogue.players, text, key=normalise, surname=surname_key, contains=token_in
    )
    by_full = bool(matched) and token_in(normalise(matched[0].name), text)
    player_spans: dict[tuple[int, int], list[Player]] = {}
    surname_spans: set[tuple[int, int]] = set()
    for player in matched:
        name_key = normalise(player.name)
        needle = name_key if by_full else surname_key(name_key)
        found = token_spans(needle, text)
        if not by_full:
            tokens = name_key.split()
            if len(tokens) > 1 and tokens[-1] in SUFFIXES:
                found += token_spans(f"{needle} {tokens[-1]}", text)
        for start, end in found:
            player_spans.setdefault((start, end), []).append(player)
            if not by_full:
                surname_spans.add((start, end))

    # Teams: name, nickname, city, then a three-capital abbreviation. An abbreviation that
    # is also a vocabulary word or a league key is the word ("MLB" is the league).
    league_keys = {normalise(league.key) for league in catalogue.leagues}
    team_spans: dict[tuple[int, int], list[Team]] = {}
    team_alias: dict[tuple[int, int], str] = {}
    for hit in entities.team_hits(catalogue.teams, q, text, key=normalise, contains=token_in):
        alias_key = normalise(hit.alias)
        if hit.attribute == "abbreviation" and (
            alias_key in ALL_PHRASES or alias_key in league_keys
        ):
            continue
        for start, end in token_spans(alias_key, text):
            teams = team_spans.setdefault((start, end), [])
            if hit.team not in teams:
                teams.append(hit.team)
            team_alias.setdefault((start, end), hit.alias)

    for (start, end), players in player_spans.items():
        also_team = team_spans.pop((start, end), None)
        if also_team is not None:
            spans.append(
                _Span(
                    start,
                    end,
                    "mixed",
                    text[start:end],
                    players=tuple(players),
                    teams=tuple(also_team),
                    alias=team_alias[(start, end)],
                    by_surname=(start, end) in surname_spans,
                )
            )
        else:
            spans.append(
                _Span(
                    start,
                    end,
                    "player",
                    text[start:end],
                    players=tuple(players),
                    by_surname=(start, end) in surname_spans,
                )
            )
    for (start, end), teams in team_spans.items():
        spans.append(
            _Span(
                start,
                end,
                "team",
                text[start:end],
                teams=tuple(teams),
                alias=team_alias[(start, end)],
            )
        )

    # Leagues, the catalogue's prop words, and the fixed tables.
    for league in catalogue.leagues:
        key = normalise(league.key)
        for start, end in token_spans(key, text):
            spans.append(_Span(start, end, "league", key, value=league.key))
    carried = _carried_keys(catalogue.leagues)
    carried_words = _carried_prop_words(carried)
    vocabulary: list[tuple[str, str, object]] = [
        (phrase, "cprop", key) for phrase, key in carried_words.items()
    ]
    vocabulary += [
        (phrase, "not_carried", entry)
        for phrase, entry in NOT_CARRIED.items()
        if phrase not in carried_words
    ]
    vocabulary += [(phrase, "game", word) for phrase, word in GAME_WORDS.items()]
    vocabulary += [
        (phrase, "prop", key) for phrase, key in PROP_WORDS.items() if phrase not in carried_words
    ]
    vocabulary += [(phrase, "opponent", None) for phrase in OPPONENT_WORDS]
    vocabulary += [(phrase, "date", None) for phrase in DATE_WORDS]
    vocabulary += [(phrase, "filler", None) for phrase in FILLER]
    for phrase, kind, value in vocabulary:
        for start, end in token_spans(phrase, text):
            spans.append(_Span(start, end, kind, phrase, value=value))
    return spans


def _keep(spans: list[_Span]) -> list[_Span]:
    """Greedy: the longer span first; on a tie the kind order, then the leftmost. A span
    that overlaps a kept span is dropped."""
    kept: list[_Span] = []
    for span in sorted(spans, key=lambda s: (-s.length, _KIND_ORDER[s.kind], s.start)):
        if not any(span.overlaps(other) for other in kept):
            kept.append(span)
    return sorted(kept, key=lambda s: s.start)


def _leftovers(text: str, kept: list[_Span]) -> tuple[list[_Span], list[str]]:
    """Number spans, and the runs of words that nothing recognised."""
    numbers: list[_Span] = []
    runs: list[str] = []
    current: list[str] = []
    position = 0
    for token in text.split(" "):
        start, end = position, position + len(token)
        position = end + 1
        if any(s.start <= start and end <= s.end for s in kept):
            if current:
                runs.append(" ".join(current))
                current = []
            continue
        if _NUMBER.match(token):
            numbers.append(_Span(start, end, "number", token))
            if current:
                runs.append(" ".join(current))
                current = []
            continue
        current.append(token)
    if current:
        runs.append(" ".join(current))
    return numbers, runs


def _parse(q: str, text: str, catalogue: Catalogue) -> _Parsed:
    kept = _keep(_collect_spans(q, text, catalogue))
    numbers, runs = _leftovers(text, kept)
    return _Parsed(
        q=q,
        catalogue=catalogue,
        spans=sorted([*kept, *numbers], key=lambda s: s.start),
        unrecognised=runs,
        teams_by_id={t.id: t for t in catalogue.teams},
        leagues_by_key={league.key: league for league in catalogue.leagues},
        league_order={league.key: i for i, league in enumerate(catalogue.leagues)},
    )


# ------------------------------------------------------------------- answers
@dataclass
class _Answer:
    status: str
    reason: str
    explanation: str
    target: SearchTargetOut | None = None
    choices: list[SearchChoiceOut] = field(default_factory=list)
    truncated: bool = False
    #: Sentences added at the end, in order.
    notes: list[str] = field(default_factory=list)


def _out(parsed: _Parsed, answer: _Answer, notes: list[str]) -> SearchResultOut:
    sentences = [answer.explanation, *answer.notes, *notes]
    if answer.truncated:
        sentences.append(explain.TRUNCATED)
    return SearchResultOut(
        status=answer.status,  # type: ignore[arg-type]
        reason=answer.reason,  # type: ignore[arg-type]
        explanation=" ".join(s for s in sentences if s),
        recognised=[
            SearchSpanOut(text=s.text, kind=_SHOWN_KIND[s.kind])  # type: ignore[arg-type]
            for s in parsed.spans
        ],
        unrecognised=list(parsed.unrecognised),
        target=answer.target,
        choices=answer.choices,
        truncated=answer.truncated,
    )


def resolve(
    q: str,
    pins: Pins,
    catalogue: Catalogue,
    today: date,
    *,
    signed_in: bool = False,
) -> SearchResultOut:
    """The answer for one phrase. Raises :class:`ApiError` 422 for an empty or too long
    phrase and for a pin that does not apply to it."""
    # Rule 1. Safeguards, on the whole message, before any length check or lookup.
    signals = safeguards.detect(q, today=today)
    if signals.case is not None:
        # A count for operations. Never the phrase, and nothing that identifies anyone.
        logger.info(
            "market_search_support_reply",
            extra={"case": signals.case, "signed_in": signed_in},
        )
        return SearchResultOut(
            status="support",
            reason=signals.case,
            explanation=safeguards.reply(signals),
            recognised=[],
            unrecognised=[],
            target=None,
            choices=[],
            truncated=False,
        )
    if signals.certainty:
        return SearchResultOut(
            status="unclear",
            reason="certainty",
            explanation=explain.CERTAINTY,
            recognised=[],
            unrecognised=[],
            target=None,
            choices=[],
            truncated=False,
        )

    # Rule 2. Normalise and limit.
    text = normalise_phrase(q)  # not memoised: the phrase is not kept
    if not text:
        raise ApiError(422, "empty_query", explain.EMPTY_QUERY)
    if len(text) > MAX_MATCH_CHARACTERS:
        raise ApiError(422, "query_too_long", explain.QUERY_TOO_LONG)

    # Rule 3. Spans.
    parsed = _parse(q, text, catalogue)
    notes = [explain.NUMBERS_NOT_USED] if parsed.has_numbers else []

    # Rules 4 and 5 do not depend on the pins.
    early = _not_carried_or_unclear(parsed)
    if early is not None:
        return _out(parsed, early, notes)
    answer = _decide(parsed, pins, with_targets=True)
    return _out(parsed, answer, notes)


def _not_carried_or_unclear(parsed: _Parsed) -> _Answer | None:
    has_players = bool(parsed.kept("player", "mixed"))
    team_spans = parsed.kept("team")
    # Rule 4. Not-carried words: the first one in the text decides. A score unit (runs,
    # goals) with a team and no player is left to rule 8 (team totals).
    for span in parsed.kept("not_carried"):
        entry = span.value
        if not isinstance(entry, NotCarried):
            continue
        if (
            entry.reason == "other_market"
            and entry.market in SCORE_UNITS
            and team_spans
            and not has_players
        ):
            continue
        if entry.reason == "part_of_game":
            return _Answer("not_carried", "part_of_game", explain.PART_OF_GAME)
        if entry.reason == "team_total":
            single = [s.teams[0].name for s in team_spans if len(s.teams) == 1]
            names = single if len(single) == 2 and len(team_spans) == 2 else single[:1]
            return _Answer("not_carried", "team_total", explain.team_total(names))
        if entry.reason == "futures":
            return _Answer("not_carried", "futures", explain.FUTURES)
        if entry.reason == "alternate_lines":
            return _Answer("not_carried", "alternate_lines", explain.ALTERNATE_LINES)
        if entry.reason == "parlay":
            return _Answer("not_carried", "parlay", explain.PARLAY)
        return _Answer("not_carried", "other_market", explain.other_market(str(entry.name)))
    # Rule 5. Unrecognised words, dates first.
    if parsed.kept("date"):
        return _Answer("unclear", "date_words", explain.DATE_WORDS)
    if parsed.unrecognised:
        return _Answer("unclear", "unrecognised_words", explain.UNRECOGNISED)
    return None


# ------------------------------------------------------------------ deciding
@dataclass
class _Named:
    """The markets the phrase names."""

    props: list[str]
    games: list[tuple[_Span, GameWord]]
    score_units: list[str]


def _named(parsed: _Parsed, players: bool) -> _Named:
    """The market words in text order, read against the kind of entity (rule 8, first
    part). In a player phrase a game "total" whose last word is a prop word is that prop
    word, and is filler when a prop word is also present."""
    props: list[str] = []
    games: list[tuple[_Span, GameWord]] = []
    score_units: list[str] = []
    market_spans = parsed.kept("cprop", "prop", "game", "not_carried")
    prop_present = any(s.kind in ("cprop", "prop") for s in market_spans)
    carried_words = _carried_prop_words(_carried_keys(parsed.catalogue.leagues))
    for span in market_spans:
        if span.kind in ("cprop", "prop"):
            key = str(span.value)
            props.append(key)
            if key in SCORE_UNITS:
                score_units.append(key)
        elif span.kind == "game" and isinstance(span.value, GameWord):
            word = span.value
            if players and word.market == "total":
                last = span.text.split()[-1]
                reread = carried_words.get(last) or PROP_WORDS.get(last)
                if reread is not None and last != span.text:
                    props.append(reread)
                    continue
                if prop_present:
                    continue
            games.append((span, word))
        elif (
            span.kind == "not_carried"
            and isinstance(span.value, NotCarried)
            and span.value.market in SCORE_UNITS
        ):
            # Only a score unit left by rule 4 reaches here (a team phrase).
            score_units.append(str(span.value.market))
    return _Named(props, games, score_units)


#: Span kinds after which a team is no longer the opponent. A name that is both a team and
#: a player is not one of them: it is not yet known to be a player, and a team that stays
#: the opponent only narrows the players less.
_ENDS_OPPONENT = frozenset({"player", "cprop", "prop", "game", "not_carried"})


def _repeats(group: _Group, other: _Group) -> bool:
    """True when ``group`` only names ``other``'s team again ("Hawks Riverton": Riverton is
    also the Bears, of another league, who cannot be in the Hawks' game). Only on the same
    side: a group after an opponent word is never the team before it. A team it adds in a
    league of ``other``'s teams could be a second team in the game, so it is not a repeat."""
    if group.opponent != other.opponent or not other.ids() < group.ids():
        return False
    leagues = {t.league for t in other.teams}
    return not any(t.league in leagues for t in group.teams if t.id not in other.ids())


def _same_side(groups: list[_Group]) -> list[_Group]:
    """Two groups on the same side naming the same teams merge, and a group that only
    repeats another is dropped. Groups on opposite sides of an opponent word never merge."""
    merged: list[_Group] = []
    for group in groups:
        if not any(m.opponent == group.opponent and m.ids() == group.ids() for m in merged):
            merged.append(group)
    return [g for g in merged if not any(_repeats(g, o) for o in merged if o is not g)]


def _exclude_across(groups: list[_Group]) -> Team | None:
    """In a phrase of teams only, a game's two sides are two different teams: a team that
    one side names alone is taken out of the other side's group ("Giants vs New York" is
    the Giants and the Jets). Returns the team when it is all the other side could mean."""
    if len(groups) != 2 or groups[0].opponent == groups[1].opponent:
        return None
    for one, other in ((groups[0], groups[1]), (groups[1], groups[0])):
        if len(one.teams) == 1:
            other.teams = tuple(t for t in other.teams if t.id != one.teams[0].id)
            if not other.teams:
                return one.teams[0]
    return None


def _no_game_across(parsed: _Parsed, groups: list[_Group]) -> _Answer | None:
    """A team named alone against a name of several teams, none of which has a listed game
    with it ("Knicks vs New York", where New York is otherwise the Giants and the Jets): there
    is nothing worth choosing, so it is ``no_game``. When any of them has a game, every one
    is still offered."""
    if len(groups) != 2 or groups[0].opponent == groups[1].opponent:
        return None
    singles = [g for g in groups if len(g.teams) == 1]
    if len(singles) != 1:
        return None
    one = singles[0].teams[0]
    other = groups[1] if groups[0] is singles[0] else groups[0]
    ids = other.ids()
    for event in parsed.events():
        pair = {event.home_team_id, event.away_team_id}
        if one.id in pair and pair & ids:
            return None
    return _Answer("no_match", "no_game", explain.no_game_against(one.name, other.alias))


def _decide(parsed: _Parsed, pins: Pins, *, with_targets: bool) -> _Answer:
    leagues = parsed.league_keys

    # Rule 6. Groups, mixed spans and player candidates.
    groups: list[_Group] = []
    mixed: list[_Mixed] = []
    players: list[Player] = []
    # An opponent word reaches every team after it (league words, numbers and filler
    # between do not stop it) until the next player or market word.
    opponent = False
    for span in parsed.spans:
        if span.kind == "opponent":
            opponent = True
        elif span.kind in _ENDS_OPPONENT:
            opponent = False
        if span.kind == "team":
            groups.append(_Group(span.teams, opponent, span.alias, span.start))
        elif span.kind == "mixed":
            mixed.append(_Mixed(span.players, span.teams, opponent, span.alias, span.start))
        elif span.kind == "player":
            for player in span.players:
                if player not in players:
                    players.append(player)
    had_players = bool(players)
    by_surname = any(s.by_surname for s in parsed.kept("player", "mixed"))

    if leagues:
        wanted = set(leagues)
        for group in groups:
            group.teams = tuple(t for t in group.teams if t.league in wanted)
            if not group.teams:
                return _Answer(
                    "no_match",
                    "not_in_league",
                    explain.not_in_league(parsed.league_text(leagues), players=False),
                )
        players = [p for p in players if p.league in wanted]
        if had_players and not players:
            return _Answer(
                "no_match",
                "not_in_league",
                explain.not_in_league(parsed.league_text(leagues), players=True),
            )
        still: list[_Mixed] = []
        for item in mixed:
            item.players = tuple(p for p in item.players if p.league in wanted)
            item.teams = tuple(t for t in item.teams if t.league in wanted)
            if item.players and item.teams:
                still.append(item)
            elif item.teams:
                groups.append(_Group(item.teams, item.opponent, item.alias, item.start))
            elif item.players:
                players.extend(p for p in item.players if p not in players)
                had_players = True
            else:
                return _Answer(
                    "no_match",
                    "not_in_league",
                    explain.not_in_league(parsed.league_text(leagues), players=True),
                )
        mixed = still

    # Pins are used in the order rule 9 asks: a name that is both a team and a player
    # first (each answered by a team pin, or by the player pin when it names one of its
    # players), then, in a phrase without players, the open groups in text order. A pin
    # never answers a question that was not asked and is never silently ignored.
    groups.sort(key=lambda g: g.start)
    by_player = pins.player_id is not None and any(
        p.id == pins.player_id for item in mixed for p in item.players
    )
    unanswered = [item for item in mixed if not any(p.id == pins.player_id for p in item.players)]
    used: set[int] = set()
    for team_id in pins.team_id:
        answered = next((m for m in unanswered if any(t.id == team_id for t in m.teams)), None)
        if answered is not None:
            unanswered.remove(answered)
            mixed.remove(answered)
            chosen_team = next(t for t in answered.teams if t.id == team_id)
            groups.append(_Group((chosen_team,), answered.opponent, answered.alias, answered.start))
            used.add(len(groups) - 1)
            continue
        placed = False
        if not had_players and not by_player:
            for index, group in enumerate(groups):
                if index in used or len(group.teams) < 2:
                    continue
                chosen = [t for t in group.teams if t.id == team_id]
                if chosen:
                    group.teams = (chosen[0],)
                    used.add(index)
                    placed = True
                    break
        if not placed:
            raise invalid_choice()
    groups.sort(key=lambda g: g.start)

    groups = _same_side(groups)
    if len(groups) > 2:
        return _Answer("no_match", "too_many_teams", explain.TOO_MANY_TEAMS)
    if not had_players:
        own_opponent = _exclude_across(groups)
        if own_opponent is not None:
            return _Answer("no_match", "no_game", explain.own_opponent(own_opponent.name))

    # Rule 7. Entity candidates. In a phrase with players, a team on one side only narrows
    # them when it is not the opponent; teams on both sides of an opponent word (a game)
    # narrow them to either side, so word order never picks between two players of the
    # game. No group is offered as a choice.
    notes: list[str] = []
    if had_players:
        own = [g for g in groups if not g.opponent]
        if own and len(own) < len(groups):
            notes.append(explain.BOTH_SIDES_USED)
            own = groups
        elif groups and not own:
            notes.append(explain.OPPONENT_NOT_USED)
        if own:
            allowed = {t.id for g in own for t in g.teams}
            players = [p for p in players if p.team_id in allowed]
            if not players:
                names = [t.name for g in own for t in g.teams]
                return _Answer(
                    "no_match", "no_player_on_team", explain.no_player_on_team(names), notes=notes
                )
    if pins.player_id is not None:
        pool = players + [p for item in mixed for p in item.players]
        chosen_player = next((p for p in pool if p.id == pins.player_id), None)
        if chosen_player is None:
            raise invalid_choice()
        players = [chosen_player]
        mixed = [item for item in mixed if chosen_player not in item.players]
        had_players = True
    if pins.event_id is not None and (had_players or not groups):
        raise invalid_choice()
    if not had_players and not mixed and not groups:
        return _Answer("no_match", "no_entity", explain.NO_ENTITY)

    named = _named(parsed, players=had_players)
    answer = _decide_markets_and_choices(
        parsed, pins, groups, mixed, players, named, by_surname, with_targets
    )
    answer.notes = notes + answer.notes
    return answer


def _decide_markets_and_choices(
    parsed: _Parsed,
    pins: Pins,
    groups: list[_Group],
    mixed: list[_Mixed],
    players: list[Player],
    named: _Named,
    by_surname: bool,
    with_targets: bool,
) -> _Answer:
    # Rule 8. Market words against the kind of entity, when every candidate is one kind.
    if not mixed:
        if players:
            if named.games:
                _span, word = named.games[0]
                label = word.label or market_label(word.market)
                return _Answer(
                    "not_carried",
                    "game_market_needs_team",
                    explain.game_market_needs_team(label, team_named=bool(groups)),
                )
        else:
            failure = _team_market_check(parsed, groups, named)
            if failure is not None:
                return failure

    # Rule 9. Entity choice.
    if not mixed and not players:
        dead_end = _no_game_across(parsed, groups)
        if dead_end is not None:
            return dead_end
    if mixed:
        return _choose_mixed(parsed, pins, mixed[0], named, with_targets)
    if len(players) > 1:
        return _choose_players(parsed, pins, players, named, by_surname, with_targets)
    if not players:
        open_group = next((g for g in groups if len(g.teams) > 1), None)
        if open_group is not None:
            return _choose_teams(parsed, pins, open_group, with_targets)

    # Rule 10. One player.
    if players:
        return _player_market(parsed, pins, players[0], named, with_targets)

    # Rules 11 and 12. A game, then its market.
    return _event_market(parsed, pins, groups, named, with_targets)


def _team_market_check(parsed: _Parsed, groups: list[_Group], named: _Named) -> _Answer | None:
    """Rule 8 for a team phrase: a player market or a team total is not carried, and a
    game market that no candidate team's league offers is answered from the league before
    any game is read."""
    if named.props or named.score_units:
        first = _first_market_word(parsed) or (named.score_units or named.props)[0]
        if first in SCORE_UNITS:
            names = [g.teams[0].name for g in groups if len(g.teams) == 1]
            names = names if len(names) == 2 and len(groups) == 2 else names[:1]
            return _Answer("not_carried", "team_total", explain.team_total(names))
        return _Answer(
            "not_carried", "prop_needs_player", explain.prop_needs_player(market_label(first))
        )
    teams = [t for g in groups for t in g.teams]
    team_leagues = [parsed.leagues_by_key.get(t.league) for t in teams]
    known = [lg for lg in team_leagues if lg is not None]
    league_names = parsed.league_text([t.league for t in teams])
    for _span, word in named.games:
        label = word.label or market_label(word.market)
        if word.league is not None and not any(t.league == word.league for t in teams):
            return _Answer(
                "not_carried",
                "market_not_offered",
                explain.league_has_no_market(league_names, label, draw=False),
            )
        if word.draw and not any(lg.has_draw for lg in known):
            return _Answer(
                "not_carried",
                "market_not_offered",
                explain.league_has_no_market(league_names, label, draw=True),
            )
        if not any(word.market in lg.markets for lg in known):
            return _Answer(
                "not_carried",
                "market_not_offered",
                explain.league_has_no_market(league_names, label, draw=False),
            )
    return None


def _first_market_word(parsed: _Parsed) -> str | None:
    """The key of the first prop word or score unit in the text."""
    for span in parsed.kept("cprop", "prop", "not_carried"):
        if span.kind in ("cprop", "prop"):
            return str(span.value)
        if isinstance(span.value, NotCarried) and span.value.market in SCORE_UNITS:
            return span.value.market
    return None


def _named_game_keys(named: _Named) -> list[str]:
    keys: list[str] = []
    for _span, word in named.games:
        if word.market not in keys:
            keys.append(word.market)
    return keys


def _unique(keys: Sequence[str]) -> list[str]:
    out: list[str] = []
    for key in keys:
        if key not in out:
            out.append(key)
    return out


# ------------------------------------------------------------------- targets
def _player_out(player: Player, parsed: _Parsed) -> SearchPlayerOut:
    return SearchPlayerOut(
        id=player.id,
        name=player.name,
        team=parsed.team_name(player.team_id),
        league=player.league,
        position=player.position,
    )


def _event_out(event: Event, parsed: _Parsed) -> SearchEventOut:
    return SearchEventOut(
        id=event.id,
        league=event.league,
        home_team=parsed.team_name(event.home_team_id),
        away_team=parsed.team_name(event.away_team_id),
        start_time=event.start_time,
        status=event.status,
    )


def _target(
    parsed: _Parsed, key: str, *, player: Player | None = None, event: Event | None = None
) -> SearchTargetOut:
    """The only constructor of :class:`SearchTargetOut`. Exactly one player or one event,
    and a key it carries; anything else raises (fails closed)."""
    if (player is None) == (event is None):
        raise ValueError("a target is one player or one event")
    if player is not None:
        if key not in carried_props(player, parsed.leagues_by_key.get(player.league)):
            raise ValueError(f"{player.id} does not carry {key}")
        href = f"/app/props/{quote(player.id, safe='')}?market={quote(key, safe='')}"
        return SearchTargetOut(
            kind="player_market",
            market=key,
            market_label=market_label(key),
            href=href,
            player=_player_out(player, parsed),
            event=None,
        )
    assert event is not None
    if key not in EVENT_MARKETS or key not in event.markets:
        raise ValueError(f"{event.id} does not carry {key}")
    href = f"/app/games/{quote(event.id, safe='')}?market={quote(key, safe='')}"
    return SearchTargetOut(
        kind="event_market",
        market=key,
        market_label=market_label(key),
        href=href,
        player=None,
        event=_event_out(event, parsed),
    )


def _choice_target(parsed: _Parsed, refine: Pins, with_targets: bool) -> SearchTargetOut | None:
    """The target when choosing this settles every other dimension: the same rules, run
    again with the choice applied."""
    if not with_targets:
        return None
    try:
        answer = _decide(parsed, refine, with_targets=False)
    except ApiError:
        return None
    return answer.target if answer.status == "resolved" else None


def _distinct(choices: list[SearchChoiceOut]) -> list[SearchChoiceOut]:
    """The (label, detail) pairs of one answer are pairwise distinct: two catalogue records
    that still read the same (the same name, team, position and number) get their id."""
    seen: set[tuple[str, str]] = set()
    for choice in choices:
        if (choice.label, choice.detail) in seen:
            refine = choice.refine
            ident = refine.player_id or refine.event_id or (refine.team_id or [""])[-1]
            choice.detail = f"{choice.detail}, id {ident}"
        seen.add((choice.label, choice.detail))
    return choices


def _limit[T](items: Sequence[T], room: int = MAX_CHOICES) -> tuple[list[T], bool]:
    """The first ``room`` items and whether any were left out. Targets are only worked
    out for the items listed."""
    return list(items[: max(room, 0)]), len(items) > room


# ------------------------------------------------------------------- choices
def _order_players(parsed: _Parsed, players: Sequence[Player]) -> list[Player]:
    return sorted(
        players,
        key=lambda p: (
            parsed.league_order.get(p.league, 1_000),
            parsed.team_name(p.team_id),
            p.name,
            p.id,
        ),
    )


def _order_teams(parsed: _Parsed, teams: Sequence[Team]) -> list[Team]:
    return sorted(teams, key=lambda t: (parsed.league_order.get(t.league, 1_000), t.name, t.id))


def _player_choices(
    parsed: _Parsed,
    pins: Pins,
    ordered: list[Player],
    named: _Named,
    with_targets: bool,
) -> list[SearchChoiceOut]:
    shared = {
        (p.team_id, p.position)
        for p in ordered
        if sum(1 for o in ordered if (o.team_id, o.position) == (p.team_id, p.position)) > 1
    }
    keys = _unique(named.props)
    choices: list[SearchChoiceOut] = []
    for player in ordered:
        team, league, position = _player_detail_parts(player, parsed)
        parts = [team, league, position]
        if (player.team_id, player.position) in shared:
            parts.append(f"No. {player.jersey_number}")
        carried = carried_props(player, parsed.leagues_by_key.get(player.league))
        missing = [k for k in keys if k not in carried]
        if missing:
            parts.append(f"no {market_label(missing[0])} market")
        refine = replace(pins, player_id=player.id)
        choices.append(
            SearchChoiceOut(
                label=player.name,
                detail=", ".join(parts),
                start_time=None,
                refine=refine.out(),
                target=None if missing else _choice_target(parsed, refine, with_targets),
            )
        )
    return choices


def _choose_players(
    parsed: _Parsed,
    pins: Pins,
    players: list[Player],
    named: _Named,
    by_surname: bool,
    with_targets: bool,
) -> _Answer:
    listed, truncated = _limit(_order_players(parsed, players))
    choices = _distinct(_player_choices(parsed, pins, listed, named, with_targets))
    facts = [_player_detail_parts(p, parsed) for p in players]
    differences = [
        name
        for index, name in enumerate(("team", "league", "position"))
        if len({fact[index] for fact in facts}) > 1
    ]
    surnames = {_display_surname(p) for p in players}
    surname = next(iter(surnames)) if by_surname and len(surnames) == 1 else None
    return _Answer(
        "choose",
        "entity",
        explain.choose_players(surname, differences),
        choices=choices,
        truncated=truncated,
    )


def _team_choices(
    parsed: _Parsed, pins: Pins, ordered: Sequence[Team], with_targets: bool
) -> list[SearchChoiceOut]:
    choices: list[SearchChoiceOut] = []
    for team in ordered:
        refine = replace(pins, team_id=(*pins.team_id, team.id))
        choices.append(
            SearchChoiceOut(
                label=team.name,
                detail=f"{league_label(team.league)}, {team.city}",
                start_time=None,
                refine=refine.out(),
                target=_choice_target(parsed, refine, with_targets),
            )
        )
    return choices


def _choose_teams(parsed: _Parsed, pins: Pins, group: _Group, with_targets: bool) -> _Answer:
    listed, truncated = _limit(_order_teams(parsed, group.teams))
    choices = _distinct(_team_choices(parsed, pins, listed, with_targets))
    differences = [
        name
        for name, values in (
            ("league", {t.league for t in group.teams}),
            ("city", {t.city for t in group.teams}),
        )
        if len(values) > 1
    ]
    return _Answer(
        "choose",
        "entity",
        explain.choose_teams(group.alias, differences),
        choices=choices,
        truncated=truncated,
    )


def _choose_mixed(
    parsed: _Parsed, pins: Pins, item: _Mixed, named: _Named, with_targets: bool
) -> _Answer:
    teams, teams_cut = _limit(_order_teams(parsed, item.teams))
    players, players_cut = _limit(_order_players(parsed, item.players), MAX_CHOICES - len(teams))
    choices = _distinct(
        _team_choices(parsed, pins, teams, with_targets)
        + _player_choices(parsed, pins, players, named, with_targets)
    )
    truncated = teams_cut or players_cut
    return _Answer(
        "choose",
        "entity",
        explain.choose_mixed(item.alias),
        choices=choices,
        truncated=truncated,
    )


def _market_choices(
    parsed: _Parsed,
    pins: Pins,
    keys: Sequence[str],
    entity_detail: str,
    *,
    player: Player | None = None,
    event: Event | None = None,
) -> list[SearchChoiceOut]:
    return [
        SearchChoiceOut(
            label=market_label(key),
            detail=entity_detail,
            start_time=None,
            refine=pins.out(),
            target=_target(parsed, key, player=player, event=event),
        )
        for key in keys
    ]


def _player_market(
    parsed: _Parsed, pins: Pins, player: Player, named: _Named, with_targets: bool
) -> _Answer:
    # Rule 10. Every prop key named must be carried for this player.
    carried = carried_props(player, parsed.leagues_by_key.get(player.league))
    if not carried:
        return _Answer("not_carried", "no_markets", explain.no_markets(player.name))
    keys = _unique(named.props)
    for key in keys:
        if key not in carried:
            return _Answer(
                "not_carried",
                "prop_not_carried",
                explain.prop_not_carried(
                    market_label(key), player.name, [market_label(k) for k in carried]
                ),
            )
    # Rule 12. The market.
    team = parsed.team_name(player.team_id)
    if len(keys) == 1:
        return _Answer(
            "resolved",
            "player_market",
            explain.resolved_player(
                player.name, team, league_label(player.league), market_label(keys[0])
            ),
            target=_target(parsed, keys[0], player=player),
        )
    detail = f"{player.name} ({team})"
    if not keys:
        listed, truncated = _limit(carried)
        choices = _market_choices(parsed, pins, listed, detail, player=player)
        return _Answer(
            "choose",
            "market",
            explain.choose_market(player.name),
            choices=choices,
            truncated=truncated,
        )
    listed, truncated = _limit([k for k in carried if k in keys])
    choices = _market_choices(parsed, pins, listed, detail, player=player)
    return _Answer(
        "choose", "market", explain.SEVERAL_MARKETS, choices=choices, truncated=truncated
    )


def _event_market(
    parsed: _Parsed, pins: Pins, groups: list[_Group], named: _Named, with_targets: bool
) -> _Answer:
    # Rule 11. The games that include every named team.
    team_ids = [g.teams[0].id for g in groups]
    team_names = [g.teams[0].name for g in groups]
    candidates = sorted(
        (
            e
            for e in parsed.events()
            if all(t in (e.home_team_id, e.away_team_id) for t in team_ids)
        ),
        key=lambda e: (e.start_time, e.id),
    )
    keys = _named_game_keys(named)
    total_note = [explain.GAME_TOTAL_NOTE] if len(groups) == 1 and "total" in keys else []
    if pins.event_id is not None:
        pinned = next((e for e in candidates if e.id == pins.event_id), None)
        if pinned is None:
            raise invalid_choice()
        candidates = [pinned]
    if not candidates:
        return _Answer("no_match", "no_game", explain.no_game(team_names))
    for key in keys:
        if not any(key in e.markets for e in candidates):
            label = market_label(key)
            if len(candidates) == 1:
                event = candidates[0]
                return _Answer(
                    "not_carried",
                    "market_not_offered",
                    explain.event_has_no_market(
                        parsed.team_name(event.away_team_id),
                        parsed.team_name(event.home_team_id),
                        label,
                        [market_label(k) for k in event.markets if k in EVENT_MARKETS],
                    ),
                )
            return _Answer(
                "not_carried",
                "market_not_offered",
                explain.league_has_no_market(
                    parsed.league_text([e.league for e in candidates]), label, draw=False
                ),
            )
    if len(candidates) > 1:
        listed_events, truncated = _limit(candidates)
        choices: list[SearchChoiceOut] = []
        for event in listed_events:
            parts = [league_label(event.league), explain.start_text(event.start_time), event.status]
            missing = [k for k in keys if k not in event.markets]
            if missing:
                parts.append(f"no {market_label(missing[0])} market")
            refine = replace(pins, event_id=event.id)
            choices.append(
                SearchChoiceOut(
                    label=explain.matchup(
                        parsed.team_name(event.away_team_id),
                        parsed.team_name(event.home_team_id),
                    ),
                    detail=", ".join(parts),
                    start_time=event.start_time,
                    refine=refine.out(),
                    target=None if missing else _choice_target(parsed, refine, with_targets),
                )
            )
        if len(groups) == 2:
            sentence = explain.choose_event_two_teams(team_names[0], team_names[1])
        else:
            opponents = {
                e.away_team_id if e.home_team_id == team_ids[0] else e.home_team_id
                for e in candidates
            }
            sentence = explain.choose_event_one_team(team_names[0], len(opponents) > 1)
        return _Answer(
            "choose",
            "event",
            sentence,
            choices=_distinct(choices),
            truncated=truncated,
            notes=total_note,
        )

    # Rule 12. The market of the one game.
    event = candidates[0]
    away = parsed.team_name(event.away_team_id)
    home = parsed.team_name(event.home_team_id)
    offered = [k for k in event.markets if k in EVENT_MARKETS]
    for key in keys:
        if key not in offered:
            return _Answer(
                "not_carried",
                "market_not_offered",
                explain.event_has_no_market(
                    away, home, market_label(key), [market_label(k) for k in offered]
                ),
            )
    if len(keys) == 1:
        return _Answer(
            "resolved",
            "event_market",
            explain.resolved_event(away, home, event.start_time, market_label(keys[0])),
            target=_target(parsed, keys[0], event=event),
            notes=total_note,
        )
    detail = f"{explain.matchup(away, home)}, {explain.start_text(event.start_time)}"
    if not keys:
        if not offered:
            return _Answer(
                "not_carried", "no_markets", explain.no_markets(explain.matchup(away, home))
            )
        listed, truncated = _limit(offered)
        choices_out = _market_choices(parsed, pins, listed, detail, event=event)
        return _Answer(
            "choose",
            "market",
            explain.choose_market(explain.matchup(away, home)),
            choices=choices_out,
            truncated=truncated,
        )
    listed, truncated = _limit([k for k in offered if k in keys])
    choices_out = _market_choices(parsed, pins, listed, detail, event=event)
    return _Answer(
        "choose",
        "market",
        explain.SEVERAL_MARKETS,
        choices=choices_out,
        truncated=truncated,
        notes=total_note,
    )
