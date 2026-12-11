"""The proposal of Import-First Setup (F14): built from the user's recent bets or one slip,
and **writes nothing**.

Bounded per request: the 100 most recent bets (one indexed query), their legs read 200 rows
at a time and at most 2,000 in all (100 bets x 20 legs), each leg matched as it is read
and only its team hits kept; a slip is at most 4,000 characters. The one number, the unit
size, comes from the registered method ``onboarding.unit_size`` through the carrier.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..checkbet.parser import SlipRefused, parse
from ..checkbet.service import lexicon_of
from ..db import Bet, BetLeg, WatchlistItem
from ..errors import ApiError
from ..profile.catalog import MAX_BOOKS_HELD, UNKNOWN_STATE
from ..profile.reader import held_books, stored_row, user_state
from ..provenance.collector import Provenance
from ..providers import SportsDataProvider
from . import copy
from .resolve import GAME, SELECTION, Sample, Teams, books
from .schemas import (
    MAX_PROPOSED_TEAMS,
    MAX_UNMATCHED_SPORTSBOOKS,
    BookProposalOut,
    OnboardingProposalIn,
    OnboardingProposalOut,
    StateProposalOut,
    TeamProposalOut,
    UnitSizeProposalOut,
    UnmatchedSportsbookOut,
)

logger = logging.getLogger("oddvex.onboarding")

#: The most recent bets a proposal reads.
RECENT_BETS = 100
#: Legs per bet a bet can hold (``bets/schemas.py``), so the legs read are bounded even for
#: a row written before that limit.
MAX_LEGS_PER_BET = 20
#: Leg rows held in memory at once.
LEG_BATCH = 200

_UNIT_BIND = {"amount": "unit_size", "sample_size": "sample_size"}


def _cents(value: Decimal | None) -> str | None:
    """A stored or written stake as the method's two-decimal text (stakes are cents)."""
    return None if value is None else f"{value:.2f}"


def _from_bets(db: Session, user_id: str, teams: Teams) -> list[Sample]:
    rows = db.execute(
        select(Bet.id, Bet.placed_at, Bet.stake, Bet.sportsbook)
        .where(Bet.user_id == user_id)
        .order_by(Bet.placed_at.desc(), Bet.id.desc())
        .limit(RECENT_BETS)
    ).all()
    samples = [
        Sample(index, row.placed_at, _cents(row.stake), row.sportsbook)
        for index, row in enumerate(rows)
    ]
    if not rows:
        return samples
    index_of = {row.id: n for n, row in enumerate(rows)}
    result = db.execute(
        select(BetLeg.bet_id, BetLeg.position, BetLeg.selection, BetLeg.event_label)
        .where(BetLeg.bet_id.in_(list(index_of)))
        .order_by(BetLeg.bet_id, BetLeg.position)
        .limit(RECENT_BETS * MAX_LEGS_PER_BET)
        .execution_options(yield_per=LEG_BATCH)
    )
    try:
        for bet_id, position, selection, event_label in result:
            sample = index_of[bet_id]
            teams.add_text(sample, position, SELECTION, selection)
            teams.add_text(sample, position, GAME, event_label)
    finally:
        result.close()
    return samples


def _from_slip(text: str, teams: Teams) -> list[Sample]:
    try:
        slip = parse(text, teams.lexicon)
    except SlipRefused as error:
        raise ApiError(422, error.code, error.message, details=error.details or None) from None
    for leg in slip.legs:
        teams.add_hits(0, leg.position, SELECTION, leg.teams)
    return [Sample(0, None, _cents(slip.stake), slip.sportsbook_text)]


def _counted(samples: list[Sample]) -> Iterator[Sample]:
    return (sample for sample in samples if sample.stake is not None)


def build(
    db: Session,
    provider: SportsDataProvider,
    prov: Provenance,
    user_id: str,
    body: OnboardingProposalIn,
    now: datetime,
) -> OnboardingProposalOut:
    teams = Teams(lexicon_of(provider))
    if body.source == "slip":
        assert body.text is not None
        samples = _from_slip(body.text, teams)
    else:
        samples = _from_bets(db, user_id, teams)

    row = stored_row(db, user_id)
    held = held_books(row, provider)
    # Every stored key counts toward the limit, one the provider no longer lists included
    # (the confirm keeps it), so what is listed always fits.
    stored = set(row.books_held or ()) if row is not None else set()
    room = max(MAX_BOOKS_HELD - len(stored), 0)
    found_books = books(samples, provider, held, room, MAX_UNMATCHED_SPORTSBOOKS)
    watched = set(
        db.scalars(
            select(WatchlistItem.ref_id).where(
                WatchlistItem.user_id == user_id, WatchlistItem.kind == "team"
            )
        )
    )
    found_teams = teams.ranked(watched, MAX_PROPOSED_TEAMS)

    counted = list(_counted(samples))
    carrier = prov.carrier()
    out = carrier.calc(
        "onboarding.unit_size", stakes=[sample.stake for sample in counted], bind=_UNIT_BIND
    )
    times = [sample.placed_at for sample in counted if sample.placed_at is not None]
    unit_size = carrier.seal(
        UnitSizeProposalOut(
            amount=out["unit_size"],
            sample_size=out["sample_size"],
            reason=out["reason"],
            bets_from=min(times) if times else None,
            bets_to=max(times) if times else None,
            method=copy.UNIT_SIZE_METHOD,
        )
    )
    state = user_state(db, user_id)
    answer = OnboardingProposalOut(
        data_mode=provider.data_mode,  # type: ignore[arg-type]
        as_of=now,
        source=body.source,
        bets_considered=len(samples),
        state=StateProposalOut(
            current=state if state is not None else UNKNOWN_STATE,  # type: ignore[arg-type]
            suggested=None,
            reason="not_derivable",
            reason_text=copy.STATE_NOT_DERIVABLE,
        ),
        books=[BookProposalOut(key=b.key, name=b.name, bets=b.bets) for b in found_books.listed],
        books_already_held=found_books.already_held,
        books_more=found_books.more,
        unmatched_sportsbooks=[
            UnmatchedSportsbookOut(name=name, bets=count) for name, count in found_books.unmatched
        ],
        teams=[_team_out(provider, t.team_id, t.bets) for t in found_teams.listed],
        teams_already_watched=found_teams.already_watched,
        teams_more=found_teams.more,
        unit_size=unit_size,
    )
    # Counts only: never the slip text, a leg or a sportsbook name.
    logger.info(
        "onboarding_proposal",
        extra={
            "source": body.source,
            "bets": len(samples),
            "teams": len(answer.teams),
            "books": len(answer.books),
        },
    )
    return answer


def _team_out(provider: SportsDataProvider, team_id: str, bets: int) -> TeamProposalOut:
    team = provider.get_team(team_id)
    assert team is not None  # the lexicon holds only the provider's teams
    return TeamProposalOut(team_id=team.id, name=team.name, league=team.league, bets=bets)
