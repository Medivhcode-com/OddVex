"""Shared set-up for the sync inbox tests (F02).

Everything is synthetic: the scenarios in ``data/fixtures/sync_inbox/scenarios.json`` use
fictional teams, a fictional book and fictional ids. A scenario is replayed through the
public API only: a sync connection to :class:`ScenarioSyncProvider`, imports, bets entered
by hand and settles. ``ScenarioSyncProvider`` is registered only in the apps these tests
build; production lists only the mock provider.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.flags import service as flags
from oddvex_api.main import create_app
from oddvex_api.providers import SyntheticProvider
from oddvex_api.quant import american_to_decimal
from oddvex_api.sync import (
    Authorization,
    ExternalBet,
    ExternalLeg,
    FetchResult,
    MockSyncProvider,
    SyncProviderInfo,
    SyncRegistry,
)

from .conftest import SettingsFactory, auth_headers
from .provenance_support import FROZEN_NOW

FLAG = "sync_inbox"
FIXTURES = (
    Path(__file__).resolve().parents[3] / "data" / "fixtures" / "sync_inbox" / "scenarios.json"
)
SCENARIOS: dict[str, Any] = json.loads(FIXTURES.read_text())["scenarios"]
BOOK: str = json.loads(FIXTURES.read_text())["book"]
Headers = dict[str, str]


def _when(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def external_bet(raw: dict[str, Any]) -> ExternalBet:
    """A fixture bet as the provider sends it."""
    placed = _when(raw["placed_at"])
    assert placed is not None
    return ExternalBet(
        external_bet_id=raw["id"],
        bet_type=raw["type"],
        sportsbook=BOOK,
        stake=Decimal(raw["stake"]),
        placed_at=placed,
        legs=tuple(
            ExternalLeg(
                selection=leg["selection"],
                market=leg["market"],
                league=leg["league"],
                event_label=leg["event"],
                line=Decimal(leg["line"]) if leg.get("line") is not None else None,
                odds_decimal=american_to_decimal(leg["american"]),
                result=leg["result"],
            )
            for leg in raw["legs"]
        ),
        result=raw["result"],
        payout=Decimal(raw["payout"]) if raw["payout"] is not None else None,
        settled_at=_when(raw["settled_at"]),
    )


class ScenarioSyncProvider:
    """Serves a scenario's pages in order, one per import, each with its coverage.

    Like the mock, it keeps an ``imports`` counter in the connection's state; an import
    past the last page serves the last page again. ``coverage=False`` reports no dates.
    """

    info = SyncProviderInfo(
        key="inbox_fixture",
        name="Inbox fixture account (synthetic)",
        description="Synthetic pages for the sync inbox tests. No sportsbook is contacted.",
        is_mock=True,
        requires_credentials=False,
    )

    def __init__(self, pages: list[dict[str, Any]], *, coverage: bool = True) -> None:
        self.pages = pages
        self.coverage = coverage

    def authorize(self, options: dict[str, Any], now: datetime) -> Authorization:
        label = str(options.get("label") or "Lanternfish test account")
        return Authorization(label=label, state={"imports": 0})

    def fetch_bets(self, state: dict[str, Any], now: datetime) -> FetchResult:
        imports = int(state.get("imports", 0))
        page = self.pages[min(imports, len(self.pages) - 1)]
        first, last = (date.fromisoformat(d) for d in page["coverage"])
        return FetchResult(
            bets=tuple(external_bet(raw) for raw in page["bets"]),
            state={**state, "imports": imports + 1},
            coverage=(first, last) if self.coverage else None,
        )


def enable(app: FastAPI, key: str = FLAG, enabled: bool = True) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, key, enabled)
        db.commit()


@dataclass
class World:
    """One app, one signed-in user, one connection to the scenario provider."""

    client: TestClient
    headers: Headers
    connection_id: str
    #: Fixture keys of the bets entered by hand -> their OddVex ids.
    manual: dict[str, str] = field(default_factory=dict)

    @property
    def app(self) -> FastAPI:
        return self.client.app  # type: ignore[return-value]

    def flag(self, enabled: bool, key: str = FLAG) -> None:
        enable(self.app, key, enabled)

    def sync(self) -> dict[str, Any]:
        response = self.client.post(
            f"/v1/sync/connections/{self.connection_id}/sync", headers=self.headers
        )
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def bets(self) -> list[dict[str, Any]]:
        response = self.client.get("/v1/bets", headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def bet_id(self, external: str) -> str:
        found = [b["id"] for b in self.bets() if b["external_bet_id"] == external]
        assert len(found) == 1, external
        return found[0]

    def bet(self, bet_id: str) -> dict[str, Any]:
        response = self.client.get(f"/v1/bets/{bet_id}", headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def add_manual(self, raw: dict[str, Any]) -> str:
        body = {k: v for k, v in raw.items() if k != "ref"}
        response = self.client.post("/v1/bets", json=body, headers=self.headers)
        assert response.status_code == 201, response.text
        self.manual[raw["ref"]] = response.json()["id"]
        return response.json()["id"]  # type: ignore[no-any-return]

    def settle(self, external: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post(
            f"/v1/bets/{self.bet_id(external)}/settle", json=body, headers=self.headers
        )
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def inbox(self, **params: Any) -> dict[str, Any]:
        response = self.client.get("/v1/sync/inbox", params=params, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    def act(self, exception_id: str, action: str, status: int = 201) -> dict[str, Any]:
        response = self.client.post(
            f"/v1/sync/inbox/exceptions/{exception_id}/{action}", headers=self.headers
        )
        assert response.status_code == status, response.text
        return response.json()  # type: ignore[no-any-return]

    def revert(self, resolution_id: str, status: int = 200) -> dict[str, Any]:
        response = self.client.post(
            f"/v1/sync/inbox/resolutions/{resolution_id}/revert", headers=self.headers
        )
        assert response.status_code == status, response.text
        return response.json()  # type: ignore[no-any-return]

    def replay(self, steps: list[dict[str, Any]]) -> None:
        for step in steps:
            if "import" in step:
                self.sync()
            elif "manual" in step:
                self.add_manual(step["manual"])
            else:
                action = step["action"]
                self.settle(
                    action["settle"],
                    {"result": action["result"], "settled_at": action["settled_at"]},
                )


def build_world(
    make_settings: SettingsFactory,
    pages: list[dict[str, Any]],
    *,
    coverage: bool = True,
    flag_on: bool = True,
    email: str = "ada@example.test",
    **settings: Any,
) -> Iterator[World]:
    """A fresh app with the scenario provider registered and one connection to it."""
    app = create_app(
        make_settings(**settings),
        provider=SyntheticProvider(seed=20260101, clock=lambda: FROZEN_NOW),
        sync_registry=SyncRegistry(
            [MockSyncProvider(), ScenarioSyncProvider(pages, coverage=coverage)]
        ),
    )
    with TestClient(app) as client:
        if flag_on:
            enable(app)
        headers = auth_headers(client, email)
        response = client.post(
            "/v1/sync/connections", json={"provider": "inbox_fixture"}, headers=headers
        )
        assert response.status_code == 201, response.text
        yield World(client, headers, response.json()["id"])
    app.state.engine.dispose()


def scenario_world(make_settings: SettingsFactory, name: str, **kwargs: Any) -> Iterator[World]:
    """``build_world`` for a named scenario, with its steps replayed."""
    scenario = SCENARIOS[name]
    for world in build_world(make_settings, scenario["pages"], **kwargs):
        world.replay(scenario["steps"])
        yield world


def by_kind(inbox: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [e for e in inbox["exceptions"] if e["kind"] == kind]


def oddvex_bet_ids(exception: dict[str, Any]) -> list[str]:
    return [b["bet_id"] for b in exception["oddvex"]["bets"]]
