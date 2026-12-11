"""The fixed rules of the Today screen (F04), and the gate that runs them.

:func:`run` is the only producer of cards. It runs :data:`RULES` in their fixed order and
looks each rule's kind up in P0.6's two maps (``suppression.registry.MARKET_CARD_KINDS``
and ``OTHER_CARD_KINDS``): a kind in neither, or in both, raises ``KeyError`` (fails
closed). While the viewer is suppressed a market rule is not run at all (no query, no
card, no overflow count); the other rules run with the request's Board, which P0.6 builds
without market content for a suppressed viewer.

Each rule has its own cap and the caps add up to :data:`MAX_CARDS`, so the limit holds by
construction. Inside a rule the order is total, with an id as the last key. Nothing
depends on insertion order, dictionary order or a wall clock: ``now`` is the request
clock (the provider's ``now()``).

Every number a card shows is in an embedded ``BetOut`` (built by ``bets.service.bet_out``)
or ``EventSummaryOut`` (built by ``Board.event_summary``), the builders and registered
methods of their own routes, or is a tally.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..bets.service import bet_out, grade_pending
from ..board import Board
from ..db import AlertRule, Bet, StakeReminder, WatchlistItem
from ..notifications.service import staked_this_week, week_start
from ..provenance.records import NO_RECORD
from ..providers import Event, SportsDataProvider
from ..suppression.registry import MARKET_CARD_KINDS, MARKET_RULE_KINDS, OTHER_CARD_KINDS
from ..suppression.verdict import Verdict
from ..watchlist.service import describe, watched_event_list
from . import copy
from .schemas import (
    AlertReachedCardOut,
    LastResearchCardOut,
    OpenBetsCardOut,
    ReachedAlertOut,
    ResearchOut,
    SettlementCardOut,
    StakeReminderCardOut,
    TodayCard,
    WatchlistGameCardOut,
)

#: The most cards one answer holds; the caps of :data:`RULES` add up to it.
MAX_CARDS = 10
#: The user's oldest pending bets the settlement rule reads (with their legs).
PENDING_CHECKED = 200
#: A watched upcoming game makes a card when it starts within this window.
WATCH_WINDOW = timedelta(hours=12)
#: A market alert makes a card when it was reached within this window.
ALERT_WINDOW = timedelta(hours=24)
#: A bet OddVex cannot grade is "still open" once it was placed this long ago.
STILL_OPEN_AFTER = timedelta(hours=24)
#: Seconds between live refreshes for an account whose plan includes them.
LIVE_REFRESH_SECONDS = 60

#: Card kinds that ask for a look; open bets and last research are context.
ATTENTION_KINDS = frozenset({"settlement", "stake_reminder", "watchlist_game", "alert_reached"})

#: The settlement reasons a card is made for, from auto-settle's own decision.
_SETTLE_REASONS = frozenset({"ready_to_grade", "manual_result_required", "event_unavailable"})
_RESEARCH = re.compile(r"(event|player):([A-Za-z0-9_.-]{1,64})")


@dataclass
class Context:
    """What one request's rules read. Built by the route; read-only."""

    db: Session
    user_id: str
    now: datetime
    board: Board
    #: The ``research`` query parameter as sent, or None.
    research: str | None
    _scan: list[Bet] | None = field(default=None, repr=False)

    @property
    def provider(self) -> SportsDataProvider:
        return self.board.provider

    def pending_scan(self) -> list[Bet]:
        """The user's :data:`PENDING_CHECKED` oldest pending bets, oldest first (read once)."""
        if self._scan is None:
            rows = self.db.scalars(
                select(Bet)
                .where(Bet.user_id == self.user_id, Bet.status == "pending")
                .order_by(Bet.placed_at, Bet.id)
                .limit(PENDING_CHECKED)
            )
            self._scan = sorted(rows, key=lambda bet: (bet.placed_at, bet.id))
        return self._scan


Build = Callable[[Context, int], tuple[Sequence[TodayCard], int]]


class Rule(NamedTuple):
    kind: str
    cap: int
    #: ``build(ctx, cap)`` returns at most ``cap`` cards in order and how many matched.
    build: Build


# ------------------------------------------------------------------ 1. settlements
def settlement_reason(
    bet: Bet,
    provider: SportsDataProvider,
    events: dict[str, Event | None],
    three_way: dict[str, bool],
    now: datetime,
) -> str | None:
    """Why ``bet`` needs a look, or None.

    Auto-settle's own decision (``bets.service.grade_pending``) first: ready to grade,
    needs the user's result, or a game the provider no longer lists. A bet auto-settle
    cannot grade at all is "still open" only when no game in it is still to be played or
    under way and it was placed more than :data:`STILL_OPEN_AFTER` ago (not a future).
    """
    reason, _ = grade_pending(bet, provider, events, three_way, record=NO_RECORD)
    if reason in _SETTLE_REASONS:
        return reason
    if reason != "not_gradeable":
        return None
    for leg in bet.legs:
        if not leg.event_id:
            continue
        if leg.event_id not in events:
            events[leg.event_id] = provider.get_event(leg.event_id)
        found = events[leg.event_id]
        if found is not None and found.status != "final":
            return None
    if bet.bet_type != "future" and bet.placed_at <= now - STILL_OPEN_AFTER:
        return "open_over_a_day"
    return None


def _settlements(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    three_way = {league.key: league.has_draw for league in ctx.provider.list_leagues()}
    events: dict[str, Event | None] = {}
    matches: list[tuple[Bet, str]] = []
    for bet in ctx.pending_scan():
        reason = settlement_reason(bet, ctx.provider, events, three_way, ctx.now)
        if reason is not None:
            matches.append((bet, reason))
    cards: list[TodayCard] = []
    for bet, reason in matches[:cap]:
        title, body = copy.SETTLEMENT[reason]
        cards.append(
            SettlementCardOut(
                id=f"settlement:{bet.id}",
                reason=reason,  # type: ignore[arg-type]
                title=title,
                body=body,
                href="/app/tracker",
                bet=bet_out(bet),
            )
        )
    return cards, len(matches)


# -------------------------------------------------------------------- 2. open bets
def _open_bets(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    count = int(
        ctx.db.scalar(
            select(func.count())
            .select_from(Bet)
            .where(Bet.user_id == ctx.user_id, Bet.status == "pending")
        )
        or 0
    )
    if count == 0:
        return [], 0
    title, body = copy.OPEN_BETS
    card: TodayCard = OpenBetsCardOut(
        id="open_bets",
        title=title,
        body=body,
        href="/app/tracker",
        count=count,
        checked=len(ctx.pending_scan()),
    )
    return [card][:cap], 1


# --------------------------------------------------------------- 3. stake reminder
def _stake_reminder(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    setting = ctx.db.get(StakeReminder, ctx.user_id)
    threshold = setting.weekly_stake_threshold if setting is not None else None
    if threshold is None or staked_this_week(ctx.db, ctx.user_id, ctx.now) < threshold:
        return [], 0
    title, body = copy.STAKE_REMINDER
    card: TodayCard = StakeReminderCardOut(
        id=f"stake_reminder:{week_start(ctx.now).date().isoformat()}",
        title=title,
        body=body,
        href="/app/settings",
    )
    return [card][:cap], 1


# --------------------------------------------------------------- 4. watched games
def _watchlist_games(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    items = list(ctx.db.scalars(select(WatchlistItem).where(WatchlistItem.user_id == ctx.user_id)))
    events = watched_event_list(ctx.board, items, starts_before=ctx.now + WATCH_WINDOW)
    cards: list[TodayCard] = []
    for event in events[:cap]:
        reason = "live" if event.status == "live" else "starts_soon"
        title, body = copy.WATCHLIST_GAME[reason]
        cards.append(
            WatchlistGameCardOut(
                id=f"watchlist_game:{event.id}",
                reason=reason,
                title=title,
                body=body,
                href=f"/app/games/{event.id}",
                event=ctx.board.event_summary(event),
            )
        )
    return cards, len(events)


# --------------------------------------------------------------- 5. alerts reached
def _alerts_reached(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    rows = ctx.db.scalars(
        select(AlertRule).where(
            AlertRule.user_id == ctx.user_id,
            AlertRule.state == "triggered",
            AlertRule.kind.in_(sorted(MARKET_RULE_KINDS)),
            AlertRule.triggered_at >= ctx.now - ALERT_WINDOW,
            AlertRule.triggered_at <= ctx.now,
        )
    )
    # Sorted here, not by the database, so the order does not depend on its collation.
    ordered = sorted(
        (rule for rule in rows if rule.triggered_at is not None),
        key=lambda rule: (-rule.triggered_at.timestamp(), rule.id),  # type: ignore[union-attr]
    )
    cards: list[TodayCard] = []
    for rule in ordered[:cap]:
        assert rule.triggered_at is not None
        title, body = copy.ALERT_REACHED[rule.kind]
        cards.append(
            AlertReachedCardOut(
                id=f"alert_reached:{rule.id}",
                reason=rule.kind,  # type: ignore[arg-type]
                title=title,
                body=body,
                href=f"/app/games/{rule.event_id}" if rule.event_id else "/app/alerts",
                alert=ReachedAlertOut(
                    id=rule.id,
                    kind=rule.kind,  # type: ignore[arg-type]
                    label=rule.label,
                    league=rule.league,
                    event_id=rule.event_id,
                    triggered_at=rule.triggered_at,
                ),
            )
        )
    return cards, len(ordered)


# ---------------------------------------------------------------- 6. last research
def _last_research(ctx: Context, cap: int) -> tuple[list[TodayCard], int]:
    found = _RESEARCH.fullmatch(ctx.research or "")
    if found is None:
        return [], 0
    kind, ref_id = found.group(1), found.group(2)
    described = describe(ctx.board, kind, ref_id)
    if described is None:
        return [], 0
    label, league = described
    card: TodayCard = LastResearchCardOut(
        id=f"last_research:{kind}:{ref_id}",
        title=copy.LAST_RESEARCH_TITLE,
        body=label,
        href=f"/app/games/{ref_id}" if kind == "event" else f"/app/props/{ref_id}",
        research=ResearchOut(
            kind=kind,  # type: ignore[arg-type]
            ref_id=ref_id,
            label=label,
            league=league,  # type: ignore[arg-type]
        ),
    )
    return [card][:cap], 1


#: The rules, in the order their cards appear.
RULES: tuple[Rule, ...] = (
    Rule("settlement", 3, _settlements),
    Rule("open_bets", 1, _open_bets),
    Rule("stake_reminder", 1, _stake_reminder),
    Rule("watchlist_game", 2, _watchlist_games),
    Rule("alert_reached", 2, _alerts_reached),
    Rule("last_research", 1, _last_research),
)

#: Which ``more`` counter a rule's left-over matches go to.
_MORE = {"settlement": "settlements", "watchlist_game": "watchlist", "alert_reached": "alerts"}


def is_market_kind(kind: str) -> bool:
    """Whether a card kind is market content. ``KeyError`` for a kind in neither map or
    in both: an unclassified kind never produces a card."""
    market, other = kind in MARKET_CARD_KINDS, kind in OTHER_CARD_KINDS
    if market == other:
        raise KeyError(f"Today card kind {kind!r} must be in exactly one of MARKET_CARD_KINDS "
                       "and OTHER_CARD_KINDS (suppression/registry.py)")  # fmt: skip
    return market


def run(ctx: Context, verdict: Verdict) -> tuple[list[TodayCard], dict[str, int]]:
    """Every card of one answer, in order, and the ``more`` counters."""
    rules = RULES
    classified = [(rule, is_market_kind(rule.kind)) for rule in rules]  # all before any runs
    cards: list[TodayCard] = []
    more = dict.fromkeys(_MORE.values(), 0)
    for rule, market in classified:
        if market and verdict.suppressed:
            continue
        found, matched = rule.build(ctx, rule.cap)
        shown = list(found)[: rule.cap]
        cards.extend(shown)
        if rule.kind in _MORE:
            more[_MORE[rule.kind]] += matched - len(shown)
    if len(cards) > MAX_CARDS:  # pragma: no cover - the caps add up to MAX_CARDS
        raise AssertionError("more cards than the screen holds")
    return cards, more


def needs_attention(cards: Sequence[TodayCard]) -> bool:
    return any(card.kind in ATTENTION_KINDS for card in cards)
