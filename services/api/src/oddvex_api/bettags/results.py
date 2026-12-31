"""Results by tag (F15): the builder of ``GET /v1/bet-tags/results``. Every number comes
from ``tracker.tag_results`` (``quant/tag_results.py``); nothing is computed here."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from ..bets.service import BetFacts, load_bet_facts
from ..db import Bet, BetTagLink
from ..provenance import registry
from ..provenance.collector import NO_PROVENANCE, Provenance
from ..quant.tag_results import ROW_OUTPUTS
from . import copy
from .schemas import TagResultRowOut, TagResultsOut
from .service import tags_of

_BIND = {
    "min_settled_bets": "min_settled_bets",
    **{f"tags[*].{n}": f"tags[*].{n}" for n in ROW_OUTPUTS},
}


def _money(value: Any) -> str | None:
    return None if value is None else f"{value:.2f}"


def lines_statement(user_id: str) -> Select[tuple[str, str]]:
    """``(bet_id, tag_id)`` of every link on the user's settled bets.

    The links are found through the user's settled bets (``ix_bets_user_status``, then the
    link primary key, which starts with ``bet_id``), not through ``bet_tag_links.user_id``:
    every link's bet is its user's own (``add_links`` checks it), and on PostgreSQL a plan
    that filters the links by user can rescan all of the user's links once per bet when the
    statistics are stale (measured: 2.3 s for 5,000 bets and 25,000 links on freshly
    written tables, against 0.02 s once analysed)."""
    return (
        select(BetTagLink.bet_id, BetTagLink.tag_id)
        .join(Bet, Bet.id == BetTagLink.bet_id)
        .where(Bet.user_id == user_id, Bet.status == "settled")
    )


def tag_lines(
    db: Session, user_id: str, facts: list[BetFacts], positions: dict[str, int]
) -> list[list[Any]]:
    """The ``lines`` input: one line per settled bet with at least one tag, by bet id."""
    tagged: dict[str, list[int]] = defaultdict(list)
    for bet_id, tag_id in db.execute(lines_statement(user_id).execution_options(yield_per=2000)):
        if tag_id in positions:
            tagged[bet_id].append(positions[tag_id])
    by_id = {fact.id: fact for fact in facts}
    lines: list[list[Any]] = []
    for bet_id in sorted(tagged):
        fact = by_id.get(bet_id)
        if fact is None:
            continue
        lines.append(
            [
                bet_id,
                fact.result,
                _money(fact.stake),
                _money(fact.profit),
                fact.clv,
                sorted(tagged[bet_id]),
            ]
        )
    return lines


def tag_results(
    db: Session, user_id: str, now: datetime, prov: Provenance = NO_PROVENANCE
) -> TagResultsOut:
    tags = tags_of(db, user_id)
    positions = {tag.id: i for i, tag in enumerate(tags)}
    facts = load_bet_facts(db, user_id, settled_only=True)
    c = prov.carrier()
    out = c.calc(
        "tracker.tag_results",
        lines=tag_lines(db, user_id, facts, positions),
        tags=[tag.id for tag in tags],
        clv_method=registry.get("tracker.bet_clv").ref,
        bind=_BIND,
    )
    columns = [out[f"tags[*].{name}"] for name in ROW_OUTPUTS]
    rows = [
        TagResultRowOut(name=tag.name, **dict(zip(ROW_OUTPUTS, values, strict=True)))
        for tag, values in zip(tags, zip(*columns, strict=True), strict=True)
    ]
    return c.seal(
        TagResultsOut(
            as_of=now,
            min_settled_bets=out["min_settled_bets"],
            tags=rows,
            note=copy.RESULTS_NOTE,
        )
    )
