"""Bulk rules (F15): one predicate, :func:`matches`, for past bets and newly synced ones.

Every text condition is compared folded on both sides (``textnorm.fold``, in Python):
stored text is not normalised the same way by every writer (``build_leg`` lower-cases a
leg's market and league; ``sync/service._to_bet`` stores the provider's text as sent).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import Bet, BetLeg, BetTagRule
from ..errors import ApiError, not_found
from ..textnorm import fold
from . import copy
from .limits import CONDITION_LENGTH, MAX_RULES
from .names import invalid_rule, rule_text
from .service import add_links

TEXT_KEYS = ("sportsbook", "sport", "market")


class Conditions(BaseModel):
    """A rule's conditions, combined with AND; at least one. Text conditions match
    whatever the case and spacing of the stored text (accents count); ``market`` matches any
    leg."""

    model_config = ConfigDict(extra="forbid")

    sportsbook: str | None = Field(default=None, max_length=CONDITION_LENGTH["sportsbook"])
    sport: str | None = Field(default=None, max_length=CONDITION_LENGTH["sport"])
    bet_type: Literal["straight", "parlay", "sgp", "future"] | None = None
    market: str | None = Field(default=None, max_length=CONDITION_LENGTH["market"])
    source: Literal["manual", "sync"] | None = None


def canonical(conditions: Conditions) -> dict[str, Any]:
    """The stored form: the conditions given, text as typed. 422 ``invalid_rule`` for none
    given or a text condition that breaks the character rule."""
    data = conditions.model_dump(exclude_none=True)
    if not data:
        raise invalid_rule(copy.RULE_EMPTY)
    for key in TEXT_KEYS:
        if key in data:
            rule_text(data[key], key, CONDITION_LENGTH[key])
    return data


def folded(data: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """The comparison key of stored conditions: text folded, keys sorted."""
    return tuple(
        sorted(
            (key, fold(value) if key in TEXT_KEYS else str(value)) for key, value in data.items()
        )
    )


@dataclass(frozen=True, slots=True)
class Subject:
    """What a rule reads of one bet, every text folded."""

    sportsbook_key: str
    sport_key: str
    bet_type: str
    source: str
    market_keys: frozenset[str]


def subject_of(bet: Bet) -> Subject:
    """The subject of a loaded bet (with its legs)."""
    return Subject(
        fold(bet.sportsbook),
        fold(bet.sport),
        bet.bet_type,
        bet.source,
        frozenset(fold(leg.market) for leg in bet.legs),
    )


def subjects_of_user(db: Session, user_id: str) -> list[tuple[str, Subject]]:
    """``(bet_id, subject)`` of every bet of the account, from two column queries, in bet
    id order. The stored ``sportsbook_key`` (null on old rows) is not relied on."""
    markets: dict[str, set[str]] = defaultdict(set)
    for bet_id, market in db.execute(
        select(BetLeg.bet_id, BetLeg.market)
        .join(Bet, BetLeg.bet_id == Bet.id)
        .where(Bet.user_id == user_id)
        .execution_options(yield_per=2000)
    ):
        markets[bet_id].add(fold(market))
    rows = db.execute(
        select(Bet.id, Bet.sportsbook, Bet.sport, Bet.bet_type, Bet.source)
        .where(Bet.user_id == user_id)
        .order_by(Bet.id)
        .execution_options(yield_per=2000)
    )
    return [
        (
            bet_id,
            Subject(fold(book), fold(sport), bet_type, source, frozenset(markets.get(bet_id, ()))),
        )
        for bet_id, book, sport, bet_type, source in rows
    ]


def matches(conditions: dict[str, Any], subject: Subject) -> bool:
    """True when every condition given holds for the bet. Pure."""
    for key, value in conditions.items():
        if key == "sportsbook":
            if subject.sportsbook_key != fold(value):
                return False
        elif key == "sport":
            if subject.sport_key != fold(value):
                return False
        elif key == "bet_type":
            if subject.bet_type != value:
                return False
        elif key == "source":
            if subject.source != value:
                return False
        elif key == "market":
            if fold(value) not in subject.market_keys:
                return False
        else:
            # A stored rule only holds the keys of :class:`Conditions`.
            return False
    return True


def rules_of(db: Session, user_id: str) -> list[BetTagRule]:
    """The account's rules, oldest first."""
    return list(
        db.scalars(
            select(BetTagRule)
            .where(BetTagRule.user_id == user_id)
            .order_by(BetTagRule.created_at, BetTagRule.id)
        )
    )


def owned_rule(db: Session, user_id: str, rule_id: str) -> BetTagRule:
    rule = db.scalar(
        select(BetTagRule).where(BetTagRule.id == rule_id, BetTagRule.user_id == user_id)
    )
    if rule is None:
        raise not_found("Rule", rule_id)
    return rule


def create_rule(
    db: Session, user_id: str, tag_id: str, data: dict[str, Any], now: datetime
) -> BetTagRule:
    """A new rule, flushed. The caller holds the user lock and has checked the tag."""
    rules = rules_of(db, user_id)
    key = folded(data)
    if any(rule.tag_id == tag_id and folded(rule.conditions) == key for rule in rules):
        raise ApiError(409, "rule_exists", copy.RULE_EXISTS)
    if len(rules) >= MAX_RULES:
        raise ApiError(
            409,
            "rule_limit_reached",
            copy.RULE_LIMIT_REACHED.format(limit=MAX_RULES),
            details={"max_rules": MAX_RULES},
        )
    rule = BetTagRule(user_id=user_id, tag_id=tag_id, conditions=data, created_at=now)
    db.add(rule)
    db.flush()
    return rule


@dataclass(frozen=True, slots=True)
class ApplyTally:
    examined: int
    matched: int
    linked: int
    already: int
    skipped_full: int


def apply_rule(db: Session, user_id: str, rule: BetTagRule, now: datetime) -> ApplyTally:
    """Apply a rule to every bet of the account (idempotent). The caller holds the lock."""
    subjects = subjects_of_user(db, user_id)
    hits = [bet_id for bet_id, subject in subjects if matches(rule.conditions, subject)]
    tally = add_links(db, user_id, [(bet_id, rule.tag_id) for bet_id in hits], "rule", now)
    return ApplyTally(len(subjects), len(hits), tally.linked, tally.already, tally.skipped_full)


def pairs_for(rules: Sequence[BetTagRule], bets: Sequence[Bet]) -> list[tuple[str, str]]:
    """For each bet, the tag of every rule that matches it, in rule order."""
    pairs: list[tuple[str, str]] = []
    for bet in bets:
        subject = subject_of(bet)
        pairs.extend((bet.id, rule.tag_id) for rule in rules if matches(rule.conditions, subject))
    return pairs
