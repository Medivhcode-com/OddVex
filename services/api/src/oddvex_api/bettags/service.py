"""Bet tags (F15): tags, and the one writer of links (:func:`add_links`).

Every writer here runs under the account's row lock (:func:`lock_user`), the statement
``create_bet`` and ``run_import`` take, so the counts it checks (tags against the plan's
allowance and :data:`~.limits.MAX_TAGS`, tags per bet) cannot be passed by requests that
arrive together. Every text ordering is by code point, in Python (``(name_key, id)``),
never by the database collation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import Bet, BetTag, BetTagLink, User
from ..entitlements.service import Access, allowance_reached
from ..errors import ApiError, not_found
from . import copy
from .limits import MAX_TAGS, MAX_TAGS_PER_BET
from .names import clean_name

#: Ids per ``IN (...)`` list: far under SQLite's and PostgreSQL's parameter limits.
CHUNK = 500
VIA = ("hand", "rule", "import")


def lock_user(db: Session, user_id: str) -> None:
    """The account's row lock, held until the transaction ends: ``FOR NO KEY UPDATE`` on
    PostgreSQL (what ``with_for_update(key_share=True)`` compiles to; exclusive between two
    writers, so the allowance, cap and per-bet checks run one at a time per account, while
    a plain read or a foreign-key check is not blocked); SQLite serializes writers."""
    db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def _chunks(items: Sequence[str]) -> Iterable[Sequence[str]]:
    for start in range(0, len(items), CHUNK):
        yield items[start : start + CHUNK]


def sort_key(tag: BetTag) -> tuple[str, str]:
    """Code-point order of the folded name, then the id."""
    return (tag.name_key, tag.id)


# ------------------------------------------------------------------------ tags
def tags_of(db: Session, user_id: str) -> list[BetTag]:
    """The account's tags, in code-point order of their folded names."""
    return sorted(db.scalars(select(BetTag).where(BetTag.user_id == user_id)), key=sort_key)


def tag_count(db: Session, user_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(BetTag).where(BetTag.user_id == user_id)) or 0
    )


def bet_counts(db: Session, user_id: str) -> dict[str, int]:
    """Bets per tag of the account."""
    rows = db.execute(
        select(BetTagLink.tag_id, func.count())
        .where(BetTagLink.user_id == user_id)
        .group_by(BetTagLink.tag_id)
    )
    return {tag_id: int(count) for tag_id, count in rows}


def owned_tag(db: Session, user_id: str, tag_id: str) -> BetTag:
    """A tag by id *and* owner; another account's tag is a missing one (404)."""
    tag = db.scalar(select(BetTag).where(BetTag.id == tag_id, BetTag.user_id == user_id))
    if tag is None:
        raise not_found("Tag", tag_id)
    return tag


def name_taken() -> ApiError:
    return ApiError(409, "tag_name_taken", copy.TAG_NAME_TAKEN)


def tag_limit_reached() -> ApiError:
    return ApiError(
        409,
        "tag_limit_reached",
        copy.TAG_LIMIT_REACHED.format(limit=MAX_TAGS),
        details={"max_tags": MAX_TAGS},
    )


def check_room(access: Access, have: int, adding: int) -> None:
    """Refuse ``adding`` new tags to an account holding ``have``: the plan's allowance
    first (403 ``allowance_reached``), then the technical cap (409)."""
    if access.limit is not None and have + adding > access.limit:
        raise allowance_reached(access)
    if have + adding > MAX_TAGS:
        raise tag_limit_reached()


def create_tag(db: Session, user_id: str, text: str, access: Access, now: datetime) -> BetTag:
    """A new tag, flushed. Under the user lock: the allowance, the cap, the name."""
    name, key = clean_name(text)
    lock_user(db, user_id)
    if db.scalar(select(BetTag.id).where(BetTag.user_id == user_id, BetTag.name_key == key)):
        raise name_taken()
    check_room(access, tag_count(db, user_id), 1)
    tag = BetTag(user_id=user_id, name=name, name_key=key, created_at=now)
    db.add(tag)
    try:
        db.flush()
    except IntegrityError:
        # The same name from a request that held no lock (cannot happen through these
        # routes; kept so a race answers 409, never 500).
        db.rollback()
        raise name_taken() from None
    return tag


def rename_tag(db: Session, user_id: str, tag_id: str, text: str) -> BetTag:
    name, key = clean_name(text)
    lock_user(db, user_id)
    tag = owned_tag(db, user_id, tag_id)
    other = db.scalar(
        select(BetTag.id).where(
            BetTag.user_id == user_id, BetTag.name_key == key, BetTag.id != tag.id
        )
    )
    if other is not None:
        raise name_taken()
    tag.name, tag.name_key = name, key
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise name_taken() from None
    return tag


def delete_tag(db: Session, user_id: str, tag_id: str) -> None:
    """Delete a tag; the database removes its links and rules (ON DELETE CASCADE)."""
    lock_user(db, user_id)
    tag = owned_tag(db, user_id, tag_id)
    db.execute(delete(BetTag).where(BetTag.id == tag.id, BetTag.user_id == user_id))
    db.flush()


# ----------------------------------------------------------------------- links
@dataclass(frozen=True, slots=True)
class LinkTally:
    linked: int
    already: int
    skipped_full: int


def add_links(
    db: Session,
    user_id: str,
    pairs: Sequence[tuple[str, str]],
    via: str,
    now: datetime,
) -> LinkTally:
    """Link each ``(bet_id, tag_id)`` pair: the one writer of :class:`BetTagLink`.

    Keeps only pairs whose bet and tag both belong to ``user_id`` (the bets are read
    ``FOR NO KEY UPDATE`` on PostgreSQL, so ``delete_bet``, which does not take the user
    lock, cannot remove one between this check and the insert), drops pairs already linked,
    and adds each bet's tags in the order given until it carries :data:`MAX_TAGS_PER_BET`;
    the rest count as ``skipped_full``. The caller holds the user lock.
    """
    if via not in VIA:
        raise ValueError(f"unknown via {via!r}")
    if not pairs:
        return LinkTally(0, 0, 0)
    bet_ids = sorted({bet_id for bet_id, _ in pairs})
    tag_ids = sorted({tag_id for _, tag_id in pairs})
    owned_bets: set[str] = set()
    for part in _chunks(bet_ids):
        owned_bets.update(
            db.scalars(
                select(Bet.id)
                .where(Bet.user_id == user_id, Bet.id.in_(part))
                .with_for_update(key_share=True)
            )
        )
    owned_tags: set[str] = set()
    for part in _chunks(tag_ids):
        owned_tags.update(
            db.scalars(select(BetTag.id).where(BetTag.user_id == user_id, BetTag.id.in_(part)))
        )
    held: dict[str, set[str]] = defaultdict(set)
    for part in _chunks(sorted(owned_bets)):
        for bet_id, tag_id in db.execute(
            select(BetTagLink.bet_id, BetTagLink.tag_id).where(BetTagLink.bet_id.in_(part))
        ):
            held[bet_id].add(tag_id)
    rows: list[dict[str, object]] = []
    already = skipped = 0
    seen: set[tuple[str, str]] = set()
    for bet_id, tag_id in pairs:
        if bet_id not in owned_bets or tag_id not in owned_tags or (bet_id, tag_id) in seen:
            continue
        seen.add((bet_id, tag_id))
        tags = held[bet_id]
        if tag_id in tags:
            already += 1
        elif len(tags) >= MAX_TAGS_PER_BET:
            skipped += 1
        else:
            tags.add(tag_id)
            rows.append(
                {
                    "bet_id": bet_id,
                    "tag_id": tag_id,
                    "user_id": user_id,
                    "via": via,
                    "created_at": now,
                }
            )
    if rows:
        db.execute(insert(BetTagLink), rows)
    return LinkTally(len(rows), already, skipped)


def tag_ids_of_bets(db: Session, user_id: str, bet_ids: Sequence[str]) -> dict[str, list[str]]:
    """Each bet's tag ids, in code-point order of the tags' folded names (one query per
    :data:`CHUNK` bets)."""
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for part in _chunks(list(bet_ids)):
        for bet_id, tag_id, key in db.execute(
            select(BetTagLink.bet_id, BetTagLink.tag_id, BetTag.name_key)
            .join(BetTag, BetTag.id == BetTagLink.tag_id)
            .where(BetTagLink.user_id == user_id, BetTagLink.bet_id.in_(part))
        ):
            found[bet_id].append((key, tag_id))
    return {bet_id: [tag_id for _, tag_id in sorted(found.get(bet_id, []))] for bet_id in bet_ids}


def links_of_bet(db: Session, bet_id: str) -> list[tuple[str, str]]:
    """``[(tag_id, via), ...]`` of one bet, in code-point order of the folded names."""
    rows = db.execute(
        select(BetTagLink.tag_id, BetTagLink.via, BetTag.name_key)
        .join(BetTag, BetTag.id == BetTagLink.tag_id)
        .where(BetTagLink.bet_id == bet_id)
    )
    return [(tag_id, via) for tag_id, via, _ in sorted(rows, key=lambda r: (r[2], r[0]))]


def set_bet_tags(
    db: Session, user_id: str, bet_id: str, tag_ids: Sequence[str], now: datetime
) -> list[str]:
    """Replace a bet's tags; answers its tag ids in name order. Refused before any change:
    more than :data:`MAX_TAGS_PER_BET` (422), a repeated id (422), an id that is not one of
    the account's tags (404), a bet that is not the account's (404)."""
    if len(tag_ids) > MAX_TAGS_PER_BET:
        raise ApiError(
            422,
            "too_many_tags",
            copy.TOO_MANY_TAGS.format(limit=MAX_TAGS_PER_BET),
            details={"max_tags_per_bet": MAX_TAGS_PER_BET},
        )
    if len(set(tag_ids)) != len(tag_ids):
        raise ApiError(422, "repeated_tag", copy.REPEATED_TAG)
    lock_user(db, user_id)
    bet = db.scalar(
        select(Bet.id)
        .where(Bet.id == bet_id, Bet.user_id == user_id)
        .with_for_update(key_share=True)
    )
    if bet is None:
        raise not_found("Bet", bet_id)
    if tag_ids:
        owned = set(
            db.scalars(select(BetTag.id).where(BetTag.user_id == user_id, BetTag.id.in_(tag_ids)))
        )
        for tag_id in tag_ids:
            if tag_id not in owned:
                raise not_found("Tag", tag_id)
    keep = set(tag_ids)
    current = set(db.scalars(select(BetTagLink.tag_id).where(BetTagLink.bet_id == bet_id)))
    gone = current - keep
    if gone:
        db.execute(
            delete(BetTagLink).where(BetTagLink.bet_id == bet_id, BetTagLink.tag_id.in_(gone))
        )
    add_links(db, user_id, [(bet_id, tag_id) for tag_id in tag_ids], "hand", now)
    db.flush()
    return tag_ids_of_bets(db, user_id, [bet_id])[bet_id]
