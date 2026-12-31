"""Shared set-up for the bet tags tests (F15).

Everything is synthetic: the accounts in ``data/fixtures/bet_tags/`` use fictional books
(Northline, Summit, Cardinal), fictional teams and fictional ids. Bets are written through
the public API, through the mock sync provider, or through :class:`TagsSyncProvider` (a
synthetic sync provider registered only in the apps these tests build). Rows the API
refuses are written through the same service functions their writers use, never by raw SQL.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.bets import service as bets_service
from oddvex_api.bets.schemas import BetCreate
from oddvex_api.bettags import csvio
from oddvex_api.db import Bet, BetTagLink, User
from oddvex_api.flags import service as flags
from oddvex_api.main import create_app
from oddvex_api.provenance.records import record_for
from oddvex_api.providers import SyntheticProvider
from oddvex_api.sync import (
    Authorization,
    ExternalBet,
    ExternalLeg,
    FetchResult,
    MockSyncProvider,
    SyncProviderInfo,
    SyncRegistry,
)

from .conftest import FROZEN_NOW, SettingsFactory, auth_headers
from .provenance_support import frozen_service_clock

FLAG = "bet_tags"
FIXTURES = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "bet_tags"
Headers = dict[str, str]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def when(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


# ------------------------------------------------------------------ sync provider
def external_bet(raw: dict[str, Any]) -> ExternalBet:
    """A fixture bet as :class:`TagsSyncProvider` sends it: values exactly as written."""
    placed = when(raw["placed_at"])
    assert placed is not None
    return ExternalBet(
        external_bet_id=raw["id"],
        bet_type=raw["bet_type"],
        sportsbook=raw["sportsbook"],
        stake=Decimal(raw["stake"]),
        placed_at=placed,
        legs=tuple(
            ExternalLeg(
                selection=leg["selection"],
                market=leg["market"],
                league=leg.get("league"),
                event_label=leg.get("event_label"),
                odds_decimal=Decimal(leg["odds"]),
                closing_odds_decimal=Decimal(leg["closing"]) if leg.get("closing") else None,
                line=Decimal(leg["line"]) if leg.get("line") is not None else None,
                result=leg.get("result"),
            )
            for leg in raw["legs"]
        ),
        result=raw.get("result"),
        payout=Decimal(raw["payout"]) if raw.get("payout") is not None else None,
        settled_at=when(raw.get("settled_at")),
    )


class TagsSyncProvider:
    """Serves fixture pages in order, one per import (the last again after the end)."""

    info = SyncProviderInfo(
        key="tags_fixture",
        name="Bet tags fixture account (synthetic)",
        description="Synthetic bets for the bet tags tests. No sportsbook is contacted.",
        is_mock=True,
        requires_credentials=False,
    )

    def __init__(self, pages: list[list[dict[str, Any]]]) -> None:
        self.pages = pages

    def authorize(self, options: dict[str, Any], now: datetime) -> Authorization:
        return Authorization(label="Tags fixture account", state={"imports": 0})

    def fetch_bets(self, state: dict[str, Any], now: datetime) -> FetchResult:
        imports = int(state.get("imports", 0))
        page = self.pages[min(imports, len(self.pages) - 1)]
        return FetchResult(
            bets=tuple(external_bet(raw) for raw in page), state={**state, "imports": imports + 1}
        )


# ------------------------------------------------------------------------- apps
def make_tags_app(
    make_settings: SettingsFactory,
    pages: list[list[dict[str, Any]]] | None = None,
    **overrides: Any,
) -> FastAPI:
    provider = SyntheticProvider(seed=20260101, clock=lambda: FROZEN_NOW)
    registry = SyncRegistry([MockSyncProvider(), TagsSyncProvider(pages or [[]])])
    return create_app(make_settings(**overrides), provider=provider, sync_registry=registry)


def set_flags(app: FastAPI, **states: bool) -> None:
    with app.state.session_factory() as db:
        for key, enabled in states.items():
            flags.set_flag(db, key, enabled)
        db.commit()


def set_plan(app: FastAPI, email: str, plan: str) -> None:
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None
        user.plan = plan
        db.commit()


@dataclass
class Account:
    client: TestClient
    headers: Headers
    email: str

    @property
    def app(self) -> FastAPI:
        return self.client.app  # type: ignore[return-value]

    def call(self, method: str, path: str, status: int = 200, **kwargs: Any) -> Any:
        response = self.client.request(method, path, headers=self.headers, **kwargs)
        assert response.status_code == status, (method, path, response.text)
        return response.json() if response.content else None

    def create_tag(self, name: str, status: int = 201) -> Any:
        return self.call("POST", "/v1/bet-tags", status, json={"name": name})

    def tags(self) -> list[dict[str, Any]]:
        return self.call("GET", "/v1/bet-tags")["tags"]  # type: ignore[no-any-return]

    def tag_id(self, name: str) -> str:
        found = [t["id"] for t in self.tags() if t["name"] == name]
        assert len(found) == 1, name
        return found[0]

    def set_tags(self, bet_id: str, tag_ids: list[str], status: int = 200) -> Any:
        return self.call("PUT", f"/v1/bets/{bet_id}/tags", status, json={"tag_ids": tag_ids})

    def create_bet(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.call("POST", "/v1/bets", 201, json=body)  # type: ignore[no-any-return]

    def settle(self, bet_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self.call("POST", f"/v1/bets/{bet_id}/settle", 200, json=body)  # type: ignore[no-any-return]

    def bets(self, **params: Any) -> list[dict[str, Any]]:
        return self.call("GET", "/v1/bets", params=params)  # type: ignore[no-any-return]

    def connect(self, provider: str) -> str:
        body = self.call("POST", "/v1/sync/connections", 201, json={"provider": provider})
        return body["id"]  # type: ignore[no-any-return]

    def sync(self, connection_id: str) -> dict[str, Any]:
        return self.call("POST", f"/v1/sync/connections/{connection_id}/sync")  # type: ignore[no-any-return]

    def links(self) -> dict[str, set[tuple[str, str]]]:
        """bet id -> {(tag id, via)} read straight from the table."""
        found: dict[str, set[tuple[str, str]]] = {}
        with self.app.state.session_factory() as db:
            user_id = db.scalar(select(User.id).where(User.email == self.email))
            for bet_id, tag_id, via in db.execute(
                select(BetTagLink.bet_id, BetTagLink.tag_id, BetTagLink.via).where(
                    BetTagLink.user_id == user_id
                )
            ):
                found.setdefault(bet_id, set()).add((tag_id, via))
        return found

    def user_id(self) -> str:
        with self.app.state.session_factory() as db:
            found = db.scalar(select(User.id).where(User.email == self.email))
            assert found is not None
            return found

    def bet_rows(self) -> list[Bet]:
        with self.app.state.session_factory() as db:
            return list(db.scalars(select(Bet).where(Bet.user_id == self.user_id())))

    def export_csv(self) -> str:
        """Every page of the export, joined."""
        text, cursor = "", None
        while True:
            params = {"cursor": cursor} if cursor else {}
            page = self.call("GET", "/v1/bets/export-csv", params=params)
            text += page["csv"]
            cursor = page["next_cursor"]
            if cursor is None:
                return text

    def import_csv(self, text: str, first_row: int = 2, status: int = 200) -> Any:
        return self.call(
            "POST", "/v1/bets/import-csv", status, json={"csv": text, "first_row": first_row}
        )


def account(client: TestClient, email: str = "ada@example.test", plan: str = "premium") -> Account:
    headers = auth_headers(client, email)
    set_plan(client.app, email, plan)  # type: ignore[arg-type]
    return Account(client, headers, email)


def split_records(text: str) -> list[str]:
    """CSV records of ``text`` as written (line breaks kept), split only at a line break
    outside quotes: the rule of the web client's ``apps/web/src/lib/csv-records.ts``."""
    records: list[str] = []
    start, quoted = 0, False
    for i, char in enumerate(text):
        if char == '"':
            quoted = not quoted
        elif not quoted and char == "\n":
            records.append(text[start : i + 1])
            start = i + 1
    if start < len(text):
        records.append(text[start:])
    return records


def parts(text: str, rows_per_part: int) -> Iterator[tuple[str, int]]:
    """``(part, first_row)``: the header repeated in each part, as the web client sends."""
    records = split_records(text.removeprefix("﻿"))
    header, data = records[0], records[1:]
    for start in range(0, len(data), rows_per_part):
        yield header + "".join(data[start : start + rows_per_part]), start + 2


# ------------------------------------------------------------ the CSV account
def csv_sync_pages() -> list[list[dict[str, Any]]]:
    """The :class:`TagsSyncProvider` pages the CSV account's sync step imports."""
    steps = fixture("csv_account.json")["steps"]
    return [[bet for step in steps if step["op"] == "sync" for bet in step["bets"]]]


def csv_rows(rows: list[dict[str, Any]]) -> str:
    """A small file in the tracker's format: one pending straight at 2.0 per row, with any
    ``cells`` a row gives written over it."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(csvio.HEADER)
    for row in rows:
        cells = dict.fromkeys(csvio.HEADER, "")
        cells.update(
            bet_id=row["bet_id"],
            placed_at=row["placed_at"],
            bet_type="straight",
            sportsbook="Summit (fictional)",
            stake="10.00",
            odds_decimal="2.000000",
            odds_source="legs",
            status="pending",
            leg1_selection="Fixture selection",
            leg1_market="moneyline",
            leg1_odds_decimal="2.000000",
        )
        cells.update(row.get("cells", {}))
        for n, name in enumerate(row.get("tags", []), start=1):
            cells[f"tag_{n}"] = csvio.escape(name)
        writer.writerow([cells[column] for column in csvio.HEADER])
    return buffer.getvalue()


def build_csv_account(acct: Account) -> dict[str, str]:
    """Write ``csv_account.json`` into ``acct`` (whose app serves :func:`csv_sync_pages`)
    through every writer; returns bet id -> fixture reference."""
    refs: dict[str, str] = {}
    bets: dict[str, dict[str, Any]] = {}

    def tag(bet_id: str, names: list[str]) -> None:
        if not names:
            return
        have = {t["name"]: t["id"] for t in acct.tags()}
        for name in names:
            if name not in have:
                have[name] = acct.create_tag(name)["id"]
        acct.set_tags(bet_id, [have[name] for name in names])

    for step in fixture("csv_account.json")["steps"]:
        op = step["op"]
        if op == "create":
            bet = acct.create_bet(step["body"])
            bets[step["ref"]], refs[bet["id"]] = bet, step["ref"]
            tag(bet["id"], step["tags"])
        elif op == "settle":
            bet = bets[step["ref"]]
            body = dict(step["body"])
            if "leg_results" in body:
                body["leg_results"] = [
                    {"leg_id": leg["id"], "result": result}
                    for leg, result in zip(bet["legs"], body["leg_results"], strict=True)
                ]
            acct.settle(bet["id"], body)
        elif op == "auto_settle":
            with frozen_service_clock():
                acct.call("POST", "/v1/bets/auto-settle")
        elif op == "service_create":
            # A structured leg on an event the provider does not have (any more): the API
            # refuses it today, so it is written by the service function the API uses.
            app = acct.app
            with app.state.session_factory() as db:
                record = record_for(db, FROZEN_NOW, app.state.settings)
                stored = bets_service.create_bet(
                    acct.user_id(), BetCreate.model_validate(step["body"]), record=record
                )
                db.add(stored)
                db.commit()
                bet_id = stored.id
            refs[bet_id] = step["ref"]
            tag(bet_id, step["tags"])
        elif op == "sync":
            acct.sync(acct.connect("tags_fixture"))
            synced = {bet.external_bet_id: bet.id for bet in acct.bet_rows()}
            for raw in step["bets"]:
                refs[synced[raw["id"]]] = raw["id"]
            for external_id, names in step["tags"].items():
                tag(synced[external_id], names)
        elif op == "import":
            result = acct.import_csv(csv_rows(step["csv_rows"]))
            assert result["imported"] == len(step["csv_rows"]), result
        else:  # pragma: no cover - a fixture typo
            raise AssertionError(op)
    return refs


def with_refs(text: str, refs: dict[str, str]) -> str:
    """``text`` with every stored bet id replaced by its fixture reference."""
    for bet_id, ref in refs.items():
        text = text.replace(bet_id, ref)
    return text
