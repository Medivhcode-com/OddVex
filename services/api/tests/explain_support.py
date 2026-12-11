"""Synthetic fixtures for Tap to Explain (F07).

Everything reuses P0.2's recording (``provenance_support``): the synthetic provider (seed
20260101) at its frozen clocks, the fictional books, ``BASELINE_CASES`` and the tracker
accounts built through the API with explicit times. Nothing reads the wall clock or sleeps.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.config import Settings
from oddvex_api.main import create_app
from oddvex_api.provenance.replay import extract

from .conftest import EXTERNAL_DATABASE_URL, _reset_external_database
from .provenance_support import (
    BASELINE_CASES,
    Accounts,
    Carrier,
    Case,
    build_tracker_accounts,
    carriers_of,
    flagged_clients,
    run_case,
    set_flag_on,
)

PROVENANCE = {"provenance": "true"}
#: The flags an explanation needs.
FLAGS = ("calculation_provenance", "tap_to_explain")
#: Operations whose figures are explained by ``POST /v1/bets/explain`` (rebuilt by the
#: server) rather than by posting provenance.
TRACKER_SOURCES = {"get_bet_summary": "summary", "get_bet_analytics": "analytics"}


@dataclass
class Recorded:
    doc: dict[str, Any]
    cases: dict[str, Case]
    bodies: dict[str, Any]
    carriers: dict[str, list[Carrier]]
    accounts: Accounts
    clients: Callable[[str], TestClient]
    book_names: dict[str, str]

    def all(self) -> Iterator[Carrier]:
        for name in self.cases:
            yield from self.carriers[name]


def explain_on(client: TestClient) -> None:
    for key in FLAGS:
        set_flag_on(client, key)


@contextmanager
def recording(
    tmp_path_factory: pytest.TempPathFactory, cases: list[Case] | None = None
) -> Iterator[Recorded]:
    """Every case of ``cases`` (default ``BASELINE_CASES``) sent once with
    ``provenance=true``, both flags on, the tracker accounts written with the parameter."""
    chosen = cases if cases is not None else BASELINE_CASES
    folder = tmp_path_factory.mktemp("explain")
    if EXTERNAL_DATABASE_URL:
        _reset_external_database(EXTERNAL_DATABASE_URL)
    counter = iter(range(100))

    def make_app(**overrides: Any) -> Any:
        provider = overrides.pop("provider")
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            env="test",
            database_url=EXTERNAL_DATABASE_URL or f"sqlite:///{folder}/e-{next(counter)}.db",
            rate_limit_enabled=False,
            log_level="WARNING",
            **overrides,
        )
        return create_app(settings, provider=provider)

    with flagged_clients(make_app) as clients:
        flagged: set[str] = set()

        def client_for(clock: str) -> TestClient:
            client = clients(clock)
            if clock not in flagged:
                explain_on(client)
                flagged.add(clock)
            return client

        frozen = client_for("frozen")
        accounts = build_tracker_accounts(frozen, PROVENANCE)
        doc = frozen.app.openapi()  # type: ignore[attr-defined]
        bodies: dict[str, Any] = {}
        carriers: dict[str, list[Carrier]] = {}
        for case in chosen:
            status, content = run_case(case, client_for(case.clock), accounts, PROVENANCE)
            assert status in (200, 201), (case.name, status, content[:400])
            bodies[case.name] = json.loads(content)
            carriers[case.name] = carriers_of(doc, case.name, case.operation, bodies[case.name])
        provider = frozen.app.state.provider  # type: ignore[attr-defined]
        names = {book.key: book.name for book in provider.list_sportsbooks()}
        yield Recorded(
            doc, {c.name: c for c in chosen}, bodies, carriers, accounts, client_for, names
        )


_LEVEL = re.compile(r"\[\*\]")


def concrete(body: Any, pattern: str) -> list[tuple[str, Any]]:
    """Every element of ``pattern`` in ``body`` that is not null, as ``(path with each
    index written out, element)``."""
    found: list[tuple[str, Any]] = []
    parts = _LEVEL.split(pattern)

    def walk(value: Any, prefix: str, depth: int) -> None:
        if depth == len(parts) - 1:
            if value is not None:
                found.append((prefix + parts[depth], value))
            return
        if not isinstance(value, list):
            return
        for index, item in enumerate(value):
            walk(item, f"{prefix}{parts[depth]}[{index}]", depth + 1)

    walk(extract(body, pattern), "", 0)
    return found


def series_paths(body: Any, pattern: str) -> list[tuple[str, Any]]:
    """One path per plotted series of a list pattern (its last index written ``*``) and the
    series itself: the body a chart control sends. Empty for a pattern without a list."""
    if "[*]" not in pattern:
        return []
    seen: dict[str, Any] = {}
    for path, _ in concrete(body, pattern):
        head, _, tail = path.rpartition("[")
        series = head + "[*]" + tail[tail.index("]") + 1 :]
        if series not in seen:
            levels = [int(n) for n in re.findall(r"\[(\d+)\]", series)]
            node = extract(body, pattern)
            for level in levels:
                node = node[level]
            seen[series] = node
    return list(seen.items())


def js(value: Any) -> Any:
    """``value`` after a JavaScript ``JSON.stringify``/``JSON.parse`` round trip: every
    integral float becomes an integer (``50.0`` is written ``50``)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: js(item) for key, item in value.items()}
    if isinstance(value, list):
        return [js(item) for item in value]
    return value


def explain_body(carrier: Carrier, path: str, shown: Any, **extra: Any) -> dict[str, Any]:
    """The body a client sends: the provenance as received (JavaScript form), the path
    and the value it shows."""
    return {"provenance": js(carrier.provenance), "path": path, "shown": js(shown), **extra}


def insert_worst_case_account(client: TestClient, headers: dict[str, str]) -> None:
    """``max_bets_per_user`` settled bets whose league, sportsbook and market are the
    widest text their columns hold, written straight to the database (P0.2's worst-case
    account of ``test_provenance_limits.py``)."""
    from datetime import UTC, datetime
    from decimal import Decimal

    from sqlalchemy import insert

    from oddvex_api.db import Bet, BetLeg

    settings = client.app.state.settings  # type: ignore[attr-defined]
    me = client.get("/v1/me", headers=headers).json()
    when = datetime(2026, 3, 1, 12, tzinfo=UTC)
    bets, legs = [], []
    for i in range(settings.max_bets_per_user):
        bet_id = f"{i:032x}"
        won = bool(i % 2)
        bets.append(
            {
                "id": bet_id,
                "user_id": me["id"],
                "bet_type": "straight",
                "status": "settled",
                "result": "won" if won else "lost",
                "sport": "\x02" * 32,
                "sportsbook": "B" + "\x01" * 79,
                "stake": Decimal("10.00"),
                "odds_decimal": Decimal("2.000000"),
                "odds_source": "legs",
                "payout": Decimal("20.00") if won else Decimal("0.00"),
                "profit": Decimal("10.00") if won else Decimal("-10.00"),
                "placed_at": when,
                "settled_at": when,
                "settled_by": "user",
                "source": "manual",
                "created_at": when,
                "updated_at": when,
            }
        )
        legs.append(
            {
                "id": f"{i:031x}l",
                "bet_id": bet_id,
                "position": 0,
                "selection": "A",
                "market": "\x03" * 40,
                "league": "\x02" * 32,
                "odds_decimal": Decimal("2.000000"),
                "result": "won" if won else "lost",
            }
        )
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(insert(Bet), bets)
        db.execute(insert(BetLeg), legs)
        db.commit()


def insert_long_timeline_account(client: TestClient, headers: dict[str, str]) -> None:
    """``max_bets_per_user`` settled straight bets, one per settlement day from 2012, each
    at a stake just under ``MAX_STAKE`` (999,999.99 at decimal odds 2.13, won), written
    straight to the database: the bet summary's profit chart then has one point per bet
    and its cumulative profits pass $5 billion with cents, the longest plotted series an
    account within the limits can have."""
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from sqlalchemy import insert

    from oddvex_api.db import Bet, BetLeg

    settings = client.app.state.settings  # type: ignore[attr-defined]
    me = client.get("/v1/me", headers=headers).json()
    start = datetime(2012, 1, 1, 12, tzinfo=UTC)
    bets, legs = [], []
    for i in range(settings.max_bets_per_user):
        when = start + timedelta(days=i)
        bet_id = f"{i:032x}"
        bets.append(
            {
                "id": bet_id,
                "user_id": me["id"],
                "bet_type": "straight",
                "status": "settled",
                "result": "won",
                "sport": "nba",
                "sportsbook": "Book",
                "stake": Decimal("999999.99"),
                "odds_decimal": Decimal("2.130000"),
                "odds_source": "legs",
                "payout": Decimal("2129999.98"),
                "profit": Decimal("1129999.99"),
                "placed_at": when,
                "settled_at": when,
                "settled_by": "user",
                "source": "manual",
                "created_at": when,
                "updated_at": when,
            }
        )
        legs.append(
            {
                "id": f"{i:031x}l",
                "bet_id": bet_id,
                "position": 0,
                "selection": "A",
                "market": "moneyline",
                "league": "nba",
                "odds_decimal": Decimal("2.130000"),
                "result": "won",
            }
        )
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(insert(Bet), bets)
        db.execute(insert(BetLeg), legs)
        db.commit()
