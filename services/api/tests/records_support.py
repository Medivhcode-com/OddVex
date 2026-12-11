"""Shared by the records pack tests (F05): the synthetic fixtures, an app at a chosen
clock, bets inserted for a synthetic user, and statement imports through the real route."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import Bet, User
from oddvex_api.flags.service import set_flag
from oddvex_api.providers import SyntheticProvider

from .conftest import AppFactory, register

FIXTURES = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "records"
TRACKER = json.loads((FIXTURES / "tracker_2026.json").read_text())
EXPECTED = json.loads((FIXTURES / "expected_2026.json").read_text())
ESTIMATES = json.loads((FIXTURES / "estimate_examples.json").read_text())
A, B = "Fixture Book A", "Fixture Book B"
NEW_YEAR_2027 = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
MID_2026 = datetime(2026, 6, 15, 16, 0, tzinfo=UTC)
NY = "America/New_York"

Headers = dict[str, str]


@contextmanager
def records_client(make_app: AppFactory, now: datetime, **settings: Any) -> Iterator[TestClient]:
    """A client on an app whose clock is ``now``, with ``records_pack`` on."""
    provider = SyntheticProvider(seed=20260101, clock=lambda: now)
    with TestClient(make_app(provider=provider, **settings)) as client:
        enable(client, "records_pack")
        yield client


def enable(client: TestClient, *keys: str, on: bool = True) -> None:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        for key in keys:
            set_flag(db, key, on)
        db.commit()


def account(client: TestClient, email: str = "rec@example.test") -> tuple[Headers, str]:
    body = register(client, email)
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user_id = db.scalar(select(User.id).where(User.email == email))
    assert user_id is not None
    return {"Authorization": f"Bearer {body['access_token']}"}, user_id


def _time(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text.replace("Z", "+00:00"))


def seed_bets(client: TestClient, user_id: str, bets: list[dict[str, Any]]) -> list[str]:
    """Insert settled bets as stored rows (what the tracker holds after settlement)."""
    ids = []
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        for item in bets:
            placed = _time(item["placed_at"])
            assert placed is not None
            bet = Bet(
                user_id=user_id,
                bet_type=item.get("bet_type", "straight"),
                status="settled",
                result=item.get("result"),
                sport="nba",
                sportsbook=item["sportsbook"],
                stake=Decimal(item["stake"]),
                odds_decimal=Decimal(item.get("odds_decimal", "2.000000")),
                payout=None if item.get("payout") is None else Decimal(item["payout"]),
                profit=None if item.get("profit") is None else Decimal(item["profit"]),
                placed_at=placed,
                settled_at=_time(item.get("settled_at")),
            )
            db.add(bet)
            db.flush()
            ids.append(bet.id)
        db.commit()
    return ids


def seed_tracker(client: TestClient, user_id: str) -> list[str]:
    return seed_bets(client, user_id, TRACKER["bets"])


def simple_bet(sportsbook: str, profit: str, settled_at: str, **extra: Any) -> dict[str, Any]:
    p = Decimal(profit)
    stake = -p if p < 0 else Decimal("100.00")
    return {
        "sportsbook": sportsbook,
        "stake": f"{stake:.2f}",
        "result": "won" if p > 0 else ("lost" if p < 0 else "push"),
        "payout": f"{(stake + p) if p >= 0 else Decimal('0.00'):.2f}",
        "profit": profit,
        "placed_at": settled_at,
        "settled_at": settled_at,
        **extra,
    }


# ---------------------------------------------------------------- statements
STATEMENT_Q1: dict[str, Any] = {
    "label": "Fixture Book A, January to March",
    "kind": "sportsbook_statement",
    "sportsbook": A,
    "period_start": "2026-01-01",
    "period_end": "2026-03-31",
    "delimiter": ",",
    "date_format": "us",
    "columns": {"date": "Date", "profit": "Net"},
}
STATEMENT_MAY_DEC: dict[str, Any] = {
    "label": "Fixture Book A, May to December",
    "kind": "sportsbook_statement",
    "sportsbook": A,
    "period_start": "2026-05-01",
    "period_end": "2026-12-31",
    "delimiter": ",",
    "date_format": "iso",
    "columns": {"date": "settled", "stake": "stake", "payout": "payout"},
}
STATEMENT_PER_DAY: dict[str, Any] = {
    **STATEMENT_Q1,
    "label": "Fixture Book A, daily net",
    "columns": {"date": "Day", "profit": "Net"},
    "date_format": "iso",
}
TRACKER_EXPORT_B: dict[str, Any] = {
    "label": "Another tracker, Book B",
    "kind": "tracker_csv",
    "period_start": "2026-01-01",
    "period_end": "2026-06-30",
    "delimiter": ";",
    "date_format": "iso",
    "columns": {"date": "date", "profit": "profit", "sportsbook": "book"},
}


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_bytes().decode("utf-8")


def import_file(
    client: TestClient, headers: Headers, name: str, body: dict[str, Any], status: int = 201
) -> dict[str, Any]:
    response = client.post(
        "/v1/records/statements", json={**body, "csv": fixture_text(name)}, headers=headers
    )
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def report(
    client: TestClient, headers: Headers, year: int = 2026, tz: str = NY, **params: Any
) -> dict[str, Any]:
    response = client.get(
        f"/v1/records/tax-years/{year}", params={"tz": tz, **params}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


# ------------------------------------------------- the P0.2 fixture case (F05)
def _records_cases() -> list[Any]:
    from .provenance_support import Case

    return [
        Case(
            "records_report",
            "get_tax_year_report",
            path="/v1/records/tax-years/2026",
            params={"tz": "UTC"},
            account="main",
        )
    ]


#: The records report of P0.2's "main" fixture account, with the estimate, so that the
#: P0.2 "Done when" checks cover its numbers (``test_provenance_done_when.py``).
RECORDS_CASES = _records_cases()


def prepare_records(client: TestClient, headers: Headers) -> None:
    """Switch the records pack and the estimate on, and import a statement for one of
    the account's sportsbooks covering part of the year (so a missing period and a
    covered day both exist)."""
    enable(client, "records_pack", "tax_estimate")
    response = client.post(
        "/v1/records/statements",
        json={
            "label": "Kestrel Bets, February and March",
            "kind": "sportsbook_statement",
            "sportsbook": "Kestrel Bets",
            "period_start": "2026-02-15",
            "period_end": "2026-03-14",
            "date_format": "iso",
            "columns": {"date": "Date", "profit": "Profit"},
            "csv": "Date,Profit\n2026-03-01,5.00\n2026-03-02,-2.50\n",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
