"""Bet tags' part of the account export (F15): ``bet_tags`` and ``bet_tag_links``, the last
two members of the document. Both are null for an account with no tag (one ``EXISTS``;
no tag means no link and no rule). The tags, with their rules, are built in the head (at
most 100 tags and 20 rules); the links are streamed in batches like the other growing parts.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session, sessionmaker

from ..db import BetTag, BetTagLink
from .rules import rules_of
from .schemas import ExportBetTagLinkOut, ExportBetTagOut, ExportBetTagRuleOut
from .service import tags_of

#: Links read and written per batch (about 150 B each as JSON).
BATCH = 1000
MEMBERS = ("bet_tags", "bet_tag_links")


def head_members(session: Session, user_id: str) -> dict[str, Any]:
    """The two members as JSON-ready values: ``{}`` for an account with no tag (they stay
    null), else the tags with their rules and an empty list for the streamed links."""
    if not session.scalar(select(exists().where(BetTag.user_id == user_id))):
        return {}
    rules: dict[str, list[ExportBetTagRuleOut]] = {}
    for rule in rules_of(session, user_id):
        rules.setdefault(rule.tag_id, []).append(
            ExportBetTagRuleOut(id=rule.id, conditions=rule.conditions, created_at=rule.created_at)
        )
    tags = [
        ExportBetTagOut(
            id=tag.id, name=tag.name, created_at=tag.created_at, rules=rules.get(tag.id, [])
        ).model_dump(mode="json")
        for tag in tags_of(session, user_id)
    ]
    return {"bet_tags": tags, "bet_tag_links": []}


def link_chunks(session_factory: sessionmaker[Session], user_id: str) -> Iterator[bytes]:
    """The elements of the ``bet_tag_links`` array, one chunk per batch, without the
    brackets, paged on the primary key ``(bet_id, tag_id)`` (hex ids). Each batch is read
    in a session of its own that is closed before the chunk is handed on."""
    after: tuple[str, str] | None = None
    first = True
    while True:
        query = select(BetTagLink).where(BetTagLink.user_id == user_id)
        if after is not None:
            query = query.where(
                or_(
                    BetTagLink.bet_id > after[0],
                    and_(BetTagLink.bet_id == after[0], BetTagLink.tag_id > after[1]),
                )
            )
        with session_factory() as session:
            rows = list(
                session.scalars(query.order_by(BetTagLink.bet_id, BetTagLink.tag_id).limit(BATCH))
            )
            texts = [
                ExportBetTagLinkOut(
                    bet_id=row.bet_id,
                    tag_id=row.tag_id,
                    via=row.via,
                    created_at=row.created_at,  # type: ignore[arg-type]
                ).model_dump_json()
                for row in rows
            ]
            last = (rows[-1].bet_id, rows[-1].tag_id) if rows else None
        if not texts:
            return
        chunk = (",".join(texts) if first else "," + ",".join(texts)).encode()
        first = False
        after = last
        del texts
        yield chunk
        del chunk
        if len(rows) < BATCH:
            return
