"""The one path for acting on an exception, and the one path for undoing it (F02).

``apply()``:

1. takes the user's row lock, as imports and bet creates do, so actions, imports and
   creates of one user run one at a time;
2. checks the history cap, deleting the oldest undone entries to make room;
3. finds the exception by id in the detector's output (409 ``exception_changed`` if it has
   gone or changed: a changed exception has a new id);
4. checks the action is offered for its kind (:data:`KINDS`);
5. locks the bets it names (``SELECT ... FOR UPDATE``: bet routes do not take the user's
   lock) and runs the detector again, so what is acted on is what is stored;
6. records a dismissal, or calls the kind's corrector;
7. writes the resolution row and the audit entry. The route commits.

``revert()`` takes the same lock and calls the kind's undo, which refuses with 409
``record_changed`` when the bet is not exactly as the correction left it.

A correction changes only the user's OddVex record, never anything at a sportsbook, and
writes payout and profit only through the registered tracker methods with their record
(``tracker.imported_settlement``, or ``bets.service.settle`` with ``tracker.settle_single`` /
``tracker.settle_parlay``).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import Numeric, func, select
from sqlalchemy.orm import Session, undefer

from ..bets import service as bets_service
from ..bets.schemas import BetSettleRequest, LegResultIn
from ..bets.storage import check_money_fits
from ..bettags import service as tag_service
from ..config import Settings
from ..db import Bet, BetLeg, SyncInboxResolution, SyncSourceRecord, User, utcnow
from ..db.base import UTCDateTime
from ..deps import write_audit
from ..errors import ApiError, not_found
from ..notifications import service as notifications
from ..provenance.records import record_for
from . import limits, service, snapshot
from .detect import ACTIONS, InboxException, detect
from .keys import money_text, time_text


@dataclass(frozen=True, slots=True)
class Context:
    db: Session
    user_id: str
    now: datetime
    settings: Settings
    request: Request | None
    #: What an undo put back besides the row (bet tags, F15: ``tags_restored``).
    restored: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Outcome:
    bet_id: str | None
    other_bet_id: str | None
    change: dict[str, Any] | None
    restore: dict[str, Any] | None


Corrector = Callable[[Context, InboxException], Outcome]
Undo = Callable[[Context, SyncInboxResolution, dict[str, Any]], None]


@dataclass(frozen=True, slots=True)
class KindSpec:
    actions: tuple[str, ...]
    correct: Corrector | None = None
    revert: Undo | None = None


def _refused(message: str) -> ApiError:
    return ApiError(409, "cannot_correct", message)


def _record_changed() -> ApiError:
    return ApiError(
        409,
        "record_changed",
        "This bet has changed since the correction. Edit it by hand instead.",
    )


def _exception_changed(exception_id: str) -> ApiError:
    return ApiError(
        409,
        "exception_changed",
        "This item has changed or was already handled. Reload the inbox.",
        details={"exception_id": exception_id},
    )


def _lock_user(db: Session, user_id: str) -> None:
    db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))


def _find(db: Session, user_id: str, exception_id: str) -> InboxException:
    for exception in detect(snapshot.load(db, user_id)):
        if exception.id == exception_id:
            return exception
    raise _exception_changed(exception_id)


def _locked_bet(db: Session, user_id: str, bet_id: str | None) -> Bet | None:
    if bet_id is None:
        return None
    return db.scalar(
        select(Bet)
        .where(Bet.id == bet_id, Bet.user_id == user_id)
        .options(undefer(Bet.price_record), undefer(Bet.settle_record))
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _dump(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def _normal(value: Any) -> Any:
    """``value`` as it reads back from JSON."""
    return json.loads(_dump(value))


# -------------------------------------------------------------------------- grading
def _money(value: Decimal | None) -> str | None:
    return money_text(value) if value is not None else None


def grading_state(bet: Bet) -> dict[str, Any]:
    """The fields a grading correction changes, exactly, as text."""
    return _normal(
        {
            "status": bet.status,
            "result": bet.result,
            "payout": _money(bet.payout),
            "profit": _money(bet.profit),
            "settled_at": time_text(bet.settled_at),
            "settled_by": bet.settled_by,
            "settle_record": bet.settle_record,
            "legs": {leg.id: leg.result for leg in bet.legs},
        }
    )


def _correct_grading(ctx: Context, exception: InboxException) -> Outcome:
    db = ctx.db
    bet = _locked_bet(db, ctx.user_id, exception.bet_ids[0])
    record = db.get(SyncSourceRecord, exception.bet_ids[0], populate_existing=True)
    if bet is None or record is None or record.status != "settled" or record.result is None:
        raise _exception_changed(exception.id)
    if money_text(record.stake) != money_text(bet.stake):
        raise _refused("The source records a different stake. Edit this bet by hand.")
    if len(record.leg_results) != len(bet.legs):
        raise _refused("The source records a different number of legs. Edit this bet by hand.")
    result = record.result
    if result == "cashout" and record.payout is None:
        raise _refused("The source records a cash-out with no amount. Edit this bet by hand.")
    before_state, before_out = grading_state(bet), service.bet_out(bet)
    recorder = record_for(db, ctx.now, ctx.settings)
    settled_at = record.settled_at or ctx.now
    if record.payout is not None:
        # Exactly what an import of a settled bet writes (sync.service._to_bet).
        outputs, written = recorder.run(
            "tracker.imported_settlement",
            "settlement",
            {"stake": money_text(bet.stake), "payout": money_text(record.payout), "result": result},
        )
        payout, profit = Decimal(outputs["payout"]), Decimal(outputs["profit"])
        check_money_fits(payout)
        check_money_fits(profit, "The profit")
        # Each leg as the source recorded it, as an import writes it: its result, or none.
        # A single leg the source gave no result takes the bet's (not a cash-out's). So a
        # leg result entered earlier can never contradict the result the source gave.
        single = len(bet.legs) == 1
        for leg, given in zip(bet.legs, record.leg_results, strict=True):
            if given is not None:
                leg.result = given
            elif single and result != "cashout":
                leg.result = result
            else:
                leg.result = None
        bet.status, bet.result, bet.payout, bet.profit, bet.settle_record = (
            "settled",
            outputs["result"],
            payout,
            profit,
            written,
        )
        bet.settled_by = "user"
        bet.settled_at = settled_at
        bet.updated_at = utcnow()
    else:
        if len(bet.legs) > 1 and any(given is None for given in record.leg_results):
            raise _refused(
                "The source gave no amount and no result for every leg. Edit this bet by hand."
            )
        leg_results = [
            LegResultIn(leg_id=leg.id, result=given)  # type: ignore[arg-type]
            for leg, given in zip(bet.legs, record.leg_results, strict=True)
            if given is not None
        ]
        request = BetSettleRequest(
            result=result,  # type: ignore[arg-type]
            settled_at=settled_at,
            leg_results=leg_results or None,
        )
        try:
            # The one settlement path; it changes nothing when it refuses.
            bets_service.settle(bet, request, settled_by="user", record=recorder)
        except ApiError as exc:
            if exc.code == "result_mismatch":
                raise _refused(
                    "The source's leg results do not give its bet result. Edit this bet by hand."
                ) from exc
            raise _refused(f"{exc.message}. Edit this bet by hand.") from exc
    db.flush()
    return Outcome(
        bet_id=bet.id,
        other_bet_id=None,
        change={
            "before": before_out.model_dump(mode="json"),
            "after": service.bet_out(bet).model_dump(mode="json"),
        },
        restore={"before": before_state, "after": grading_state(bet)},
    )


def _revert_grading(ctx: Context, row: SyncInboxResolution, restore: dict[str, Any]) -> None:
    bet = _locked_bet(ctx.db, ctx.user_id, row.bet_id)
    if bet is None or grading_state(bet) != restore["after"]:
        raise _record_changed()
    before = restore["before"]
    # The stored values put back verbatim, the record with the numbers it describes, in one
    # assignment; no calculation runs.
    bet.status, bet.result, bet.payout, bet.profit, bet.settle_record = (
        before["status"],
        before["result"],
        Decimal(before["payout"]) if before["payout"] is not None else None,
        Decimal(before["profit"]) if before["profit"] is not None else None,
        before["settle_record"],
    )
    bet.settled_at = (
        datetime.fromisoformat(before["settled_at"]) if before["settled_at"] is not None else None
    )
    bet.settled_by = before["settled_by"]
    for leg in bet.legs:
        leg.result = before["legs"].get(leg.id)
    bet.updated_at = utcnow()


# ------------------------------------------------------------------------ duplicate
def _columns(row: Bet | BetLeg) -> dict[str, Any]:
    """Every column of ``row``: decimals as text, times in ISO 8601, the rest as stored."""
    values: dict[str, Any] = {}
    for column in row.__table__.columns:
        value = getattr(row, column.key)
        if isinstance(value, Decimal):
            value = str(value)
        elif isinstance(value, datetime):
            value = time_text(value)
        values[column.key] = value
    return values


def _decoded(model: type[Bet] | type[BetLeg], values: dict[str, Any]) -> dict[str, Any]:
    decoded: dict[str, Any] = {}
    for column in model.__table__.columns:
        value = values.get(column.key)
        if value is not None and isinstance(column.type, Numeric):
            value = Decimal(value)
        elif value is not None and isinstance(column.type, UTCDateTime):
            value = datetime.fromisoformat(value)
        decoded[column.key] = value
    return decoded


def _correct_duplicate(ctx: Context, exception: InboxException) -> Outcome:
    imported, by_hand = exception.bet_ids
    bet = _locked_bet(ctx.db, ctx.user_id, by_hand)
    if bet is None:
        raise _exception_changed(exception.id)
    restore: dict[str, Any] = {"bet": _columns(bet), "legs": [_columns(leg) for leg in bet.legs]}
    # Bet tags (F15): the bet's tags go with it (ON DELETE CASCADE), so the undo needs
    # them. The key is written only for a bet with tags: otherwise this is F02's restore.
    links = tag_service.links_of_bet(ctx.db, bet.id)
    if links:
        restore["tags"] = [[tag_id, via] for tag_id, via in links]
    before = service.bet_out(bet).model_dump(mode="json")
    ctx.db.delete(bet)  # its legs go with it
    ctx.db.flush()
    return Outcome(
        bet_id=by_hand,
        other_bet_id=imported,
        change={"before": before, "after": None},
        restore=restore,
    )


def _revert_duplicate(ctx: Context, row: SyncInboxResolution, restore: dict[str, Any]) -> None:
    db = ctx.db
    values = _decoded(Bet, restore["bet"])
    if db.get(Bet, values["id"]) is not None:
        raise _record_changed()
    if bets_service.count_bets(db, ctx.user_id) >= ctx.settings.max_bets_per_user:
        raise bets_service.bet_limit_reached(ctx.settings.max_bets_per_user)
    request_id = values.get("client_request_id")
    if request_id and bets_service.find_by_client_request_id(db, ctx.user_id, request_id):
        raise _record_changed()
    # As a create does: the restored bet counts towards the week's staked total.
    staked_before = notifications.staked_this_week(db, ctx.user_id, ctx.now)
    bet = Bet(**values)
    bet.legs = [BetLeg(**_decoded(BetLeg, leg)) for leg in restore["legs"]]
    db.add(bet)
    db.flush()
    if "tags" in restore:
        # Bet tags (F15): put the tags back through the one writer of links, whatever the
        # flag says now; a tag deleted since is skipped.
        restored = 0
        for via in tag_service.VIA:
            pairs = [(bet.id, tag_id) for tag_id, kind in restore["tags"] if kind == via]
            restored += tag_service.add_links(db, ctx.user_id, pairs, via, ctx.now).linked
        db.flush()
        ctx.restored["tags_restored"] = restored
    notifications.check_stake_reminder(db, ctx.user_id, staked_before, ctx.now, ctx.request)


#: kind -> what can be done with it. Closed: an unknown kind cannot be acted on, and a
#: kind without a corrector offers only dismiss (a test checks this agrees with the
#: detectors and with ``schemas.InboxKind``).
KINDS: dict[str, KindSpec] = {
    "gap": KindSpec(ACTIONS["gap"]),
    "duplicate": KindSpec(ACTIONS["duplicate"], _correct_duplicate, _revert_duplicate),
    "grading": KindSpec(ACTIONS["grading"], _correct_grading, _revert_grading),
}


# ----------------------------------------------------------------------- the paths
def _count(db: Session, *conditions: Any) -> int:
    return int(
        db.scalar(select(func.count()).select_from(SyncInboxResolution).where(*conditions)) or 0
    )


def _make_room(db: Session, user_id: str) -> None:
    """Keep the history under ``MAX_INBOX_RESOLUTIONS`` entries: when it is full, the
    oldest undone entries are deleted to make room for one more (their audit entries
    stay). Refused only when every entry is still in force."""
    over = _count(db, SyncInboxResolution.user_id == user_id) - limits.MAX_INBOX_RESOLUTIONS + 1
    if over <= 0:
        return
    oldest = list(
        db.scalars(
            select(SyncInboxResolution)
            .where(
                SyncInboxResolution.user_id == user_id,
                SyncInboxResolution.reverted_at.is_not(None),
            )
            .order_by(SyncInboxResolution.created_at, SyncInboxResolution.id)
            .limit(over)
        )
    )
    if len(oldest) < over:
        raise ApiError(
            409,
            "inbox_history_full",
            f"Your inbox history holds at most {limits.MAX_INBOX_RESOLUTIONS} entries, and "
            "every one is still in force. Undo one first.",
            details={"max_entries": limits.MAX_INBOX_RESOLUTIONS},
        )
    for row in oldest:
        db.delete(row)
    db.flush()


def apply(
    db: Session,
    user_id: str,
    exception_id: str,
    action: str,
    *,
    now: datetime,
    settings: Settings,
    request: Request | None,
) -> SyncInboxResolution:
    _lock_user(db, user_id)
    _make_room(db, user_id)
    found = _find(db, user_id, exception_id)
    spec = KINDS[found.kind]
    if action not in spec.actions:
        raise _refused("These dates can only be marked as checked.")
    if found.bet_ids:
        db.execute(
            select(Bet.id)
            .where(Bet.user_id == user_id, Bet.id.in_(found.bet_ids))
            .with_for_update()
        )
        found = _find(db, user_id, exception_id)
    shown = service.shown(db, user_id, found).model_dump(mode="json")
    ctx = Context(db, user_id, now, settings, request)
    if action == "correct" and spec.correct is not None:
        if (
            found.kind == "duplicate"
            and _count(
                db,
                SyncInboxResolution.user_id == user_id,
                SyncInboxResolution.kind == "duplicate",
                SyncInboxResolution.action == "correct",
                SyncInboxResolution.reverted_at.is_(None),
            )
            >= settings.max_bets_per_user
        ):
            raise ApiError(
                409,
                "inbox_restore_full",
                "Too many removed duplicates are kept for undoing. Undo or keep fewer first.",
                details={"max_kept": settings.max_bets_per_user},
            )
        outcome = spec.correct(ctx, found)
    else:
        ids = found.bet_ids
        outcome = Outcome(
            bet_id=ids[-1] if ids else None,
            other_bet_id=ids[0] if len(ids) > 1 else None,
            change=None,
            restore=None,
        )
    row = SyncInboxResolution(
        user_id=user_id,
        exception_id=found.id,
        kind=found.kind,
        action=action,
        bet_id=outcome.bet_id,
        other_bet_id=outcome.other_bet_id,
        connection_id=found.connection_id,
        shown=shown,
        change=outcome.change,
        restore=_dump(outcome.restore) if outcome.restore is not None else None,
        created_at=now,
    )
    db.add(row)
    db.flush()
    write_audit(
        db,
        request,
        "inbox.correct" if action == "correct" else "inbox.dismiss",
        user_id=user_id,
        entity_type="bet" if outcome.bet_id else "sync_connection",
        entity_id=outcome.bet_id or found.connection_id,
        details={
            "resolution_id": row.id,
            "exception_id": found.id,
            "kind": found.kind,
            "bet_id": outcome.bet_id,
            "other_bet_id": outcome.other_bet_id,
        },
    )
    return row


def revert(
    db: Session,
    user_id: str,
    resolution_id: str,
    *,
    now: datetime,
    settings: Settings,
    request: Request | None,
    restored: dict[str, int] | None = None,
) -> SyncInboxResolution:
    """Undo a resolution. ``restored`` (F15) receives what the undo put back besides the
    row, such as ``tags_restored``."""
    _lock_user(db, user_id)
    row = db.scalar(
        select(SyncInboxResolution).where(
            SyncInboxResolution.id == resolution_id, SyncInboxResolution.user_id == user_id
        )
    )
    if row is None:
        raise not_found("Inbox history entry", resolution_id)
    if row.reverted_at is not None:
        raise ApiError(409, "already_reverted", "This has already been undone.")
    spec = KINDS.get(row.kind)
    if row.action == "correct":
        if spec is None or spec.revert is None or row.restore is None:
            raise _record_changed()
        ctx = Context(db, user_id, now, settings, request)
        spec.revert(ctx, row, json.loads(row.restore))
        if restored is not None:
            restored.update(ctx.restored)
    row.reverted_at = now
    row.restore = None
    db.flush()
    write_audit(
        db,
        request,
        "inbox.revert",
        user_id=user_id,
        entity_type="bet" if row.bet_id else "sync_connection",
        entity_id=row.bet_id or row.connection_id,
        details={
            "resolution_id": row.id,
            "exception_id": row.exception_id,
            "kind": row.kind,
            "action": row.action,
        },
    )
    return row
