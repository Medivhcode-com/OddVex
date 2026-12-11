"""The confirm of Import-First Setup (F14): the only F14 code that writes.

:func:`confirm` stores exactly the profile fields, books and teams the body carries, in one
transaction with one commit, through P0.4's ``update_profile_adding_books`` and the watchlist's
``add_item``. Everything is checked before the first write; any error after it leaves the
transaction uncommitted (``deps.get_db`` rolls it back), so a confirm is all or nothing.
Books are added to the books already held, never replacing them: every stored key stays
stored, one the running provider no longer lists included (P0.4's
``update_profile_adding_books``).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..board import Board
from ..db import User, WatchlistItem
from ..deps import write_audit
from ..errors import ApiError, not_found
from ..profile.catalog import MAX_BOOKS_HELD, MAX_UNIT_SIZE
from ..profile.reader import stored_row
from ..profile.schemas import ProfileSettingsUpdate
from ..profile.service import (
    MIN_UNIT_SIZE,
    ProfileOwnerMissing,
    profile_out,
    update_profile_adding_books,
)
from ..quant import money
from ..ratelimit import enforce_user_limit
from ..watchlist.schemas import MAX_WATCHLIST_ITEMS
from ..watchlist.service import add_item, describe
from . import copy
from .schemas import ConfirmedWatchItemOut, OnboardingConfirmIn, OnboardingConfirmOut


def _watchlist_count(db: Session, user_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user_id)
        )
        or 0
    )


def _watchlist_full(count: int) -> ApiError:
    """409 ``watchlist_full`` with the room left beside ``count`` items."""
    return ApiError(
        409,
        "watchlist_full",
        copy.WATCHLIST_FULL.format(max_items=MAX_WATCHLIST_ITEMS),
        details={"max_items": MAX_WATCHLIST_ITEMS, "room": max(MAX_WATCHLIST_ITEMS - count, 0)},
    )


def _validated_teams(db: Session, board: Board, user_id: str, team_ids: list[str]) -> list[str]:
    """The teams of ``team_ids`` not yet followed. 404 for an unknown team, 409 when they
    would take the watchlist over :data:`MAX_WATCHLIST_ITEMS`."""
    for team_id in team_ids:
        if describe(board, "team", team_id) is None:
            raise not_found("Team", team_id)
    watched = set(
        db.scalars(
            select(WatchlistItem.ref_id).where(
                WatchlistItem.user_id == user_id, WatchlistItem.kind == "team"
            )
        )
    )
    count = _watchlist_count(db, user_id)
    new = [team_id for team_id in team_ids if team_id not in watched]
    if count + len(new) > MAX_WATCHLIST_ITEMS:
        raise _watchlist_full(count)
    return new


def _checked_books(provider: Any, stored: list[str], books_add: list[str]) -> None:
    """422 for a key the provider does not have, and for more than :data:`MAX_BOOKS_HELD`
    stored keys in all once ``books_add`` is added (a stored key the provider no longer
    lists stays stored, so it counts)."""
    known = {book.key for book in provider.list_sportsbooks()}
    unknown = sorted(set(books_add).difference(known))
    if unknown:
        raise ApiError(
            422,
            "unknown_sportsbook",
            "Unknown sportsbook key",
            details={"unknown": unknown[:MAX_BOOKS_HELD]},
        )
    if len(set(stored) | set(books_add)) > MAX_BOOKS_HELD:
        raise ApiError(
            422,
            "too_many_books",
            copy.TOO_MANY_BOOKS.format(max_books=MAX_BOOKS_HELD),
            details={"max_books": MAX_BOOKS_HELD, "room": max(MAX_BOOKS_HELD - len(stored), 0)},
        )


def _checked_unit_size(value: float | None) -> None:
    """422 ``invalid_unit_size`` (P0.4's code and details) for an amount the profile cannot
    store exactly as sent: P0.4 stores whole cents and would round a fraction of a cent half
    up, so the confirm would save a number it was not sent. The schema already holds the
    amount above 0 and at most :data:`MAX_UNIT_SIZE`, so a whole-cent amount is at least
    :data:`MIN_UNIT_SIZE` and P0.4's own check then always passes."""
    if value is None or money(Decimal(str(value))) == Decimal(str(value)):
        return
    raise ApiError(
        422,
        "invalid_unit_size",
        copy.UNIT_SIZE_WHOLE_CENTS.format(min=MIN_UNIT_SIZE, max=MAX_UNIT_SIZE),
        details={"min_unit_size": str(MIN_UNIT_SIZE), "max_unit_size": MAX_UNIT_SIZE},
    )


def _added_teams(
    db: Session, board: Board, user_id: str, team_ids: list[str]
) -> list[tuple[WatchlistItem, bool]]:
    """``add_item`` for each team. A request elsewhere that fills the watchlist after the
    check (``POST /v1/watchlist`` takes no account lock) makes ``add_item`` refuse; the
    refusal then carries the room as the confirm's own check does, counting only the items
    that stay once this transaction is rolled back."""
    added: list[tuple[WatchlistItem, bool]] = []
    for team_id in team_ids:
        try:
            added.append(add_item(db, board, user_id, "team", team_id))
        except ApiError as error:
            if error.code != "watchlist_full":
                raise
            ours = sum(1 for _, created in added if created)
            raise _watchlist_full(_watchlist_count(db, user_id) - ours) from None
    return added


def confirm(
    db: Session,
    request: Request,
    board: Board,
    user_id: str,
    body: OnboardingConfirmIn,
    now: datetime,
    *,
    dollar_view_flag: bool,
    clear_allowed: Callable[[], bool],
) -> OnboardingConfirmOut:
    """Store what the user confirmed. Raises :class:`ProfileOwnerMissing` when the account
    no longer exists (the route answers 401). The profile in the answer is the document
    ``GET /v1/me/profile`` gives: ``dollar_view`` only while its flag is on (F06) and a
    stored Clear Mode only while it is allowed (F08)."""
    provider = board.provider
    fields = body.profile.sent() if body.profile is not None else {}
    team_ids = list(dict.fromkeys(item.ref_id for item in body.watchlist))
    if not fields and not body.books_add and not team_ids:
        raise ApiError(422, "nothing_to_confirm", copy.NOTHING_TO_CONFIRM)

    # 1. The account row, locked as P0.4's writer locks it.
    owner = db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    if owner is None:
        raise ProfileOwnerMissing(user_id)

    # 2. Every check before the first write, and before the per-team charges below.
    _checked_unit_size(fields.get("unit_size"))
    new_teams = _validated_teams(db, board, user_id, team_ids)
    row = stored_row(db, user_id)
    stored = list(row.books_held or ()) if row is not None else []
    if body.books_add:
        _checked_books(provider, stored, body.books_add)
    # The route's dependency counted this request once in the writes bucket (it covers the
    # profile.update row); each team to add, a watchlist.add row, counts once more, so a
    # confirm cannot write more audit rows than the bucket allows.
    for _ in new_teams:
        enforce_user_limit(request, "writes", user_id)

    # 3. The profile (P0.4's writer; it checks the unit size before writing). Books are
    #    added inside the same write, so every stored key stays stored.
    changed: list[str] = []
    if fields or body.books_add:
        update = ProfileSettingsUpdate(**fields) if fields else None
        row, changed = update_profile_adding_books(
            db, provider, user_id, update, body.books_add, now
        )

    # 4. The teams.
    added = _added_teams(db, board, user_id, team_ids)

    # 5. The audit rows the existing routes write, then the one commit.
    if changed:
        # Names only, never values: the audit log outlives the account.
        write_audit(
            db,
            request,
            "profile.update",
            user_id=user_id,
            entity_type="profile_settings",
            entity_id=user_id,
            details={"fields": changed},
        )
    for item, created in added:
        if created:
            write_audit(
                db,
                request,
                "watchlist.add",
                user_id=user_id,
                entity_type="watchlist_item",
                entity_id=item.id,
                details={"kind": item.kind, "ref_id": item.ref_id},
            )
    answer = OnboardingConfirmOut(
        profile=profile_out(
            row, provider, now, dollar_view_flag=dollar_view_flag, clear_allowed=clear_allowed
        ),
        watchlist=[
            ConfirmedWatchItemOut(
                id=item.id,
                kind="team",
                ref_id=item.ref_id,
                label=item.label,
                league=item.league,
                created=created,
            )
            for item, created in added
        ],
    )
    db.commit()
    return answer
