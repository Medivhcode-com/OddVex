"""Archive settings changed while the archive holds rows (review round 6).

The props read takes its look-back from the settings in force when it is asked. Round 6's
capture chose the stored open offers to tombstone with the look-back in force when it ran,
counted back from its own time: after props capture had been down for longer than the
look-back, a game that left the feed meanwhile kept its open offers, and a later rise of
``ODDVEX_SNAPSHOT_HORIZON_HOURS`` made the read find them and answer ``captured`` with the
dropped game's offers shown as open.

Two rules close that, and each is pinned here on its own:

- the capture counts its window back from the last ``ok`` props capture, so the first
  props capture after any interruption tombstones every offer that can still be stored
  as open (``capture._recent_prop_events``);
- the read serves a game the prune has not reduced only beside its event row of the
  covering props capture's time (``view._held_at``), whatever the rows say.

At production settings: retention 7 days, keep 400, horizon 36 hours, odds every 360 s,
props hourly. The other settings the capture and the reads share are covered by the table
in docs/features/p0-1.md ("Settings changed later") and the third kind of reference-model
scenario (``test_archive_model.Scenario.run_changes``).
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from oddvex_api.archive import capture as capture_module
from oddvex_api.archive.capture import capture_pass
from oddvex_api.archive.schemas import ArchivedPropsOut
from oddvex_api.archive.service import archived_props
from oddvex_api.config import Settings
from oddvex_api.db import ArchivedProp

from .archive_support import START, ArchiveEnv, World, archive_env

__all__ = ["archive_env"]

H = timedelta(hours=1)


def _production(env: ArchiveEnv) -> Settings:
    settings = env.settings.model_copy(update={"snapshot_props_interval_seconds": 3600})
    assert (
        settings.snapshot_retention_days,
        settings.snapshot_keep_days,
        settings.snapshot_horizon_hours,
        settings.snapshot_odds_interval_seconds,
        settings.snapshot_prop_lookback_seconds,
    ) == (7, 400, 36, 360, 48 * 3600)
    return settings


def _passes(
    env: ArchiveEnv, world: World, settings: Settings, start: datetime, end: datetime
) -> None:
    """The worker's passes every 360 s from ``start`` to ``end``."""
    moment = start
    while moment <= end:
        world.current = moment
        capture_pass(env.engine, world, settings)
        moment += timedelta(seconds=360)


def _outage(env: ArchiveEnv) -> tuple[World, str, str, datetime, Settings]:
    """A game with four offers of one player is captured for two hours; capture is then
    down for 50 hours (longer than the 48-hour look-back) while the provider drops the
    game, and comes back for an hour. Returns the world, the game, the player, the
    first pass back and the settings."""
    settings = _production(env)
    world = World(random.Random(1))
    env.provider = world
    player = world.roster[0]
    game = world.add_game(world.teams[0], world.teams[1], START + 3 * H)
    assert len([key for key in world.offers[player.id] if key[0] == game]) == 4
    _passes(env, world, settings, START, START + 2 * H)
    world.hidden.add(game)  # played and finished while capture is down
    back = START + 2 * H + timedelta(hours=50)
    _passes(env, world, settings, back, back + H)
    return world, game, player.id, back, settings


def _latest_statuses(env: ArchiveEnv, game: str, player_id: str) -> list[str]:
    """Per offer of the player on the game, the status of its latest stored row."""
    latest: dict[tuple[str, str], tuple[datetime, str]] = {}
    with env.session_factory() as db:
        for market, book, at, status in db.execute(
            select(
                ArchivedProp.market,
                ArchivedProp.sportsbook_id,
                ArchivedProp.captured_at,
                ArchivedProp.status,
            ).where(ArchivedProp.event_id == game, ArchivedProp.player_id == player_id)
        ):
            if (market, book) not in latest or at > latest[(market, book)][0]:
                latest[(market, book)] = (at, status)
    return sorted(status for _, status in latest.values())


def _read(
    env: ArchiveEnv, world: World, settings: Settings, player_id: str, as_of: datetime
) -> ArchivedPropsOut:
    with env.session_factory() as db:
        return archived_props(db, world, settings, player_id, None, as_of)


def test_raising_the_horizon_after_a_long_interruption_never_serves_a_dropped_game(
    archive_env: ArchiveEnv,
) -> None:
    """The reviewer's reproduction (round 6, attack finding 1). As of 400 s after the
    first capture back, the read answers ``captured`` without the dropped game, with the
    settings of the capture and with the horizon raised from 36 to 60 hours (a 72-hour
    look-back, which the settings check accepts) alike. Round 6 answered the second with
    the game's four offers of 50 hours before, three of them open."""
    env = archive_env
    world, game, player_id, back, settings = _outage(env)
    as_of = back + timedelta(seconds=400)
    before = _read(env, world, settings, player_id, as_of)
    assert before.coverage.status == "captured" and before.coverage.captured_at == back
    assert not [offer for offer in before.offers if offer.event_id == game]

    raised = settings.model_copy(update={"snapshot_horizon_hours": 60})
    assert raised.snapshot_settings_problem() is None
    assert raised.snapshot_prop_lookback_seconds == 72 * 3600
    for moment in (back, as_of, back + H):
        after = _read(env, world, raised, player_id, moment)
        assert after.coverage.status == "captured", moment
        assert not [offer for offer in after.offers if offer.event_id == game], moment
        assert after.pruned_event_ids == []  # nothing was pruned: the game is just gone

    # The capture side: the first props capture back tombstoned all four offers, though
    # their open rows were older than its look-back.
    assert _latest_statuses(env, game, player_id) == ["unavailable"] * 4


def test_the_read_never_serves_open_rows_a_props_capture_did_not_hold(
    archive_env: ArchiveEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read side on its own: rows stored with round 6's tombstone window (counted
    back from the capture's own time, so the dropped game's offers stay open) are still
    not served once the look-back reaches them. The game has no event row of the props
    capture that covers T, so it was not in scope then and had no open offer."""
    env = archive_env

    def round_six_window(
        session: object, provider_name: str, now: datetime, settings: Settings
    ) -> set[str]:
        from oddvex_api.archive.view import prop_lookback

        return set(
            session.scalars(  # type: ignore[attr-defined]
                select(ArchivedProp.event_id)
                .where(
                    ArchivedProp.provider == provider_name,
                    ArchivedProp.captured_at >= now - prop_lookback(settings),
                )
                .distinct()
            )
        )

    monkeypatch.setattr(capture_module, "_recent_prop_events", round_six_window)
    world, game, player_id, back, settings = _outage(env)
    statuses = _latest_statuses(env, game, player_id)
    assert "open" in statuses and "unavailable" not in statuses  # left open, as in round 6
    raised = settings.model_copy(update={"snapshot_horizon_hours": 60})
    for moment in (back, back + timedelta(seconds=400), back + H):
        after = _read(env, world, raised, player_id, moment)
        assert after.coverage.status == "captured", moment
        assert not [offer for offer in after.offers if offer.event_id == game], moment


def test_a_game_still_in_scope_is_served_after_the_horizon_is_raised(
    archive_env: ArchiveEnv,
) -> None:
    """Liveness beside the two rules: the same interruption for a game the provider still
    lists (its start moved two days on, so it is back in scope when capture returns). Its
    offers are served as of the first capture back, with either horizon."""
    env = archive_env
    settings = _production(env)
    world = World(random.Random(1))
    env.provider = world
    player = world.roster[0]
    game = world.add_game(world.teams[0], world.teams[1], START + 3 * H)
    _passes(env, world, settings, START, START + 2 * H)
    world.games[game] = world.games[game].model_copy(
        update={"start_time": START + 2 * H + timedelta(hours=53)}
    )
    back = START + 2 * H + timedelta(hours=50)
    _passes(env, world, settings, back, back + H)
    shown = sorted(
        (offer.market, offer.sportsbook_id, offer.status)
        for offer in world.shown_offers(player.id)
        if offer.event_id == game
    )
    book_id = {book.key: book.id for book in world.list_sportsbooks()}
    for read_with in (settings, settings.model_copy(update={"snapshot_horizon_hours": 60})):
        answer = _read(env, world, read_with, player.id, back + timedelta(seconds=400))
        assert answer.coverage.status == "captured"
        served = sorted(
            (offer.market, book_id[offer.sportsbook.key], offer.status)
            for offer in answer.offers
            if offer.event_id == game
        )
        assert served == shown and len(served) == 4
