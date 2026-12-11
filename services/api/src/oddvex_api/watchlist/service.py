"""Watchlist domain logic: resolving provider entities and collecting watched events."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from ..api.schemas import EventSummaryOut
from ..board import Board
from ..db import WatchlistItem, new_id, utcnow
from ..errors import ApiError, not_found
from ..providers import Event
from .schemas import MAX_WATCHLIST_ITEMS, WatchlistItemOut

_KIND_NAMES = {"team": "Team", "player": "Player", "event": "Event"}


def describe(board: Board, kind: str, ref_id: str) -> tuple[str, str] | None:
    """``(label, league)`` of a provider entity, or ``None`` if the provider does not have it."""
    provider = board.provider
    if kind == "team":
        team = provider.get_team(ref_id)
        return (team.name, team.league) if team else None
    if kind == "player":
        player = provider.get_player(ref_id)
        return (player.name, player.league) if player else None
    event = provider.get_event(ref_id)
    if event is None:
        return None
    home, away = board.team_ref(event.home_team_id), board.team_ref(event.away_team_id)
    return f"{away.name} at {home.name}", event.league


def existing_item(db: Session, user_id: str, kind: str, ref_id: str) -> WatchlistItem | None:
    """The user's item for ``kind`` and ``ref_id`` as the database holds it now."""
    return db.scalars(
        select(WatchlistItem)
        .where(
            WatchlistItem.user_id == user_id,
            WatchlistItem.kind == kind,
            WatchlistItem.ref_id == ref_id,
        )
        .execution_options(populate_existing=True)
    ).first()


def add_item(
    db: Session, board: Board, user_id: str, kind: str, ref_id: str
) -> tuple[WatchlistItem, bool]:
    """Watch ``kind``/``ref_id`` for the user: ``(item, True)`` when it was added now,
    ``(item, False)`` when it was already watched (also when a concurrent request added it
    first). 404 ``not_found`` for something the provider does not have; 409
    ``watchlist_full`` at :data:`MAX_WATCHLIST_ITEMS` items.

    One path for ``POST /v1/watchlist`` and Import-First Setup (F14). It never commits and
    never rolls back: the insert is ``ON CONFLICT DO NOTHING``, so a concurrent insert of
    the same item cannot undo the caller's earlier writes in the same transaction.
    """
    described = describe(board, kind, ref_id)
    if described is None:
        raise not_found(_KIND_NAMES[kind], ref_id)
    existing = existing_item(db, user_id, kind, ref_id)
    if existing is not None:
        return existing, False
    count = db.scalar(
        select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user_id)
    )
    if int(count or 0) >= MAX_WATCHLIST_ITEMS:
        raise ApiError(
            409,
            "watchlist_full",
            f"A watchlist holds at most {MAX_WATCHLIST_ITEMS} items. Remove one to add another.",
            details={"max_items": MAX_WATCHLIST_ITEMS},
        )
    label, league = described
    created = new_id()
    values = {
        "id": created,
        "user_id": user_id,
        "kind": kind,
        "ref_id": ref_id,
        "label": label[:200],
        "league": league,
        "created_at": utcnow(),
    }
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        statement: Any = postgresql.insert(WatchlistItem).values(**values)
    elif dialect == "sqlite":
        statement = sqlite.insert(WatchlistItem).values(**values)
    else:  # pragma: no cover - the API runs on these two
        raise RuntimeError(f"the watchlist is not supported on {dialect}")
    db.execute(statement.on_conflict_do_nothing(index_elements=["user_id", "kind", "ref_id"]))
    item = existing_item(db, user_id, kind, ref_id)
    if item is None:  # pragma: no cover - the row was just inserted or already there
        raise RuntimeError("the watchlist item is missing after its insert")
    return item, item.id == created


def item_out(board: Board, item: WatchlistItem) -> WatchlistItemOut:
    out = WatchlistItemOut(
        id=item.id,
        kind=item.kind,  # type: ignore[arg-type]
        ref_id=item.ref_id,
        label=item.label,
        league=item.league,
        created_at=item.created_at,
        available=False,
    )
    provider = board.provider
    if item.kind == "team":
        if provider.get_team(item.ref_id) is not None:
            out.team = board.team_ref(item.ref_id)
    elif item.kind == "player":
        player = provider.get_player(item.ref_id)
        if player is not None:
            out.player = board.player_out(player)
    elif item.kind == "event":
        event = provider.get_event(item.ref_id)
        if event is not None:
            out.event = board.event_summary(event)
    out.available = any(value is not None for value in (out.team, out.player, out.event))
    return out


def watched_events(board: Board, items: Sequence[WatchlistItem]) -> list[EventSummaryOut]:
    """Live and upcoming events for the watched teams, watched players' teams and events.

    De-duplicated; live events first, then by start time.
    """
    return [board.event_summary(event) for event in watched_event_list(board, items)]


def watched_event_list(
    board: Board, items: Sequence[WatchlistItem], *, starts_before: datetime | None = None
) -> list[Event]:
    """The events :func:`watched_events` summarises, in its order, without summaries.

    With ``starts_before`` (F04's Today screen) only live events and upcoming events that
    start at or before it are kept; without it (the default) every live and upcoming
    watched event is.
    """
    provider = board.provider
    team_ids: set[str] = set()
    event_ids: list[str] = []
    for item in items:
        if item.kind == "team":
            team_ids.add(item.ref_id)
        elif item.kind == "player":
            player = provider.get_player(item.ref_id)
            if player is not None:
                team_ids.add(player.team_id)
        elif item.kind == "event":
            event_ids.append(item.ref_id)

    found: dict[str, Event] = {}
    if team_ids:
        for event in provider.list_events():
            if event.status == "final":
                continue
            if event.home_team_id in team_ids or event.away_team_id in team_ids:
                found[event.id] = event
    for event_id in event_ids:
        if event_id in found:
            continue
        watched = provider.get_event(event_id)
        if watched is not None and watched.status != "final":
            found[watched.id] = watched
    if starts_before is not None:
        found = {
            key: event
            for key, event in found.items()
            if event.status == "live" or event.start_time <= starts_before
        }
    return sorted(found.values(), key=lambda e: (e.status != "live", e.start_time, e.id))
