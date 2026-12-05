"""Shared set-up for the Check My Bet tests (F01).

Everything is synthetic: the 50 fixture slips of ``data/fixtures/check_my_bet/slips.json``
against the seeded schedule of :class:`ControlledProvider` at ``FROZEN_NOW``, with its
fictional teams, players and sportsbooks.

:func:`build_env` builds one application with the ``check_my_bet`` and
``snapshot_archive`` flags on, applies every slip's ``odds_overrides``, and runs forced
archive captures at ``FROZEN_NOW`` minus 3,600, 1,800, 1,080, 720 and 360 seconds. The
gap between the first two (1,800 s) is wider than ``snapshot_max_gap_seconds`` (840 s by
default, which these tests rely on). It then records a prune whose ``prune_cutoff`` is
``FROZEN_NOW`` minus 1,500 s and deletes one game's rows from the capture at minus 1,800 s,
as the 7-day reduction would: captures before the cutoff are the reduced region.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete

from oddvex_api.archive.capture import capture_pass, new_run
from oddvex_api.db import ArchivedEvent, ArchivedOdds
from oddvex_api.flags import service as flags
from oddvex_api.providers import OddsSnapshot

from .conftest import FROZEN_NOW, AppFactory, auth_headers
from .fakes import ControlledProvider

REPO = Path(__file__).resolve().parents[3]
SLIPS_PATH = REPO / "data" / "fixtures" / "check_my_bet" / "slips.json"
SLIPS: list[dict[str, Any]] = json.loads(SLIPS_PATH.read_text())["slips"]
BY_ID = {slip["id"]: slip for slip in SLIPS}

CAPTURE_OFFSETS = (-3600, -1800, -1080, -720, -360)
PRUNE_CUTOFF = FROZEN_NOW - timedelta(seconds=1500)
#: The game whose rows the simulated reduction removes from the capture at minus 1,800 s:
#: a Port Sable Lanterns game, so the Lanterns would look like they had one game there.
REDUCED_EVENT = "evt_nba_20260315_1"


class CountingProvider(ControlledProvider):
    """Counts the quote reads per event, so a test can show no quote was read for a leg."""

    def __init__(self) -> None:
        super().__init__()
        self.odds_reads: Counter[str] = Counter()

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        self.odds_reads[event_id] += 1
        return super().get_odds(event_id, market)


@dataclass
class SlipEnv:
    app: FastAPI
    client: TestClient
    provider: CountingProvider
    headers: dict[str, str]
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)

    def post(self, slip: dict[str, Any], **params: Any) -> Any:
        body: dict[str, Any] = {"text": slip["text"]}
        if slip.get("placed_at"):
            body["placed_at"] = slip["placed_at"]
        query: dict[str, Any] = {"books": slip["books"]} if slip.get("books") else {}
        query.update(params)  # a test's own parameters win over the slip's
        return self.client.post("/v1/check-my-bet", json=body, params=query, headers=self.headers)


def set_flags(app: FastAPI, **values: bool) -> None:
    with app.state.session_factory() as db:
        for key, enabled in values.items():
            flags.set_flag(db, key, enabled)
        db.commit()


def apply_overrides(provider: ControlledProvider) -> None:
    for slip in SLIPS:
        for override in slip.get("odds_overrides", []):
            provider.set_odds(
                override["event_id"],
                override["market"],
                [(b, s, a, [tuple(o) for o in outs]) for b, s, a, outs in override["quotes"]],
            )


def capture_archive(app: FastAPI, provider: ControlledProvider) -> None:
    settings = app.state.settings
    for offset in CAPTURE_OFFSETS:
        provider.current = FROZEN_NOW + timedelta(seconds=offset)
        report = capture_pass(
            app.state.engine, provider, settings, force=True, prune=False, reclaim=False
        )
        assert report.enabled
    reduced_at = FROZEN_NOW + timedelta(seconds=-1800)
    with app.state.session_factory() as db:
        run = new_run(provider, settings, "prune", FROZEN_NOW - timedelta(seconds=1400))
        run.prune_cutoff = PRUNE_CUTOFF
        db.add(run)
        for model in (ArchivedOdds, ArchivedEvent):
            db.execute(
                delete(model).where(
                    model.event_id == REDUCED_EVENT, model.captured_at == reduced_at
                )
            )
        db.commit()
    provider.current = FROZEN_NOW


def build_env(make_app: AppFactory, *, archive: bool = True, **settings: Any) -> Iterator[SlipEnv]:
    provider = CountingProvider()
    app = make_app(provider=provider, **settings)
    with TestClient(app) as client:
        set_flags(app, check_my_bet=True, snapshot_archive=archive)
        apply_overrides(provider)
        if archive:
            capture_archive(app, provider)
        yield SlipEnv(app, client, provider, auth_headers(client))


def oracle_match(leg: dict[str, Any]) -> tuple[Any, ...] | None:
    match = leg["match"]
    if match is None:
        return None
    return (match["event_id"], match["market"], match["outcome_key"], match["line"])
