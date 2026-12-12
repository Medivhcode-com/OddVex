"""P0.2: the flag, and that a request without ``provenance=true`` is exactly today's.

The baseline bodies (``tests/provenance_data/baseline``) were written by
``scripts/pin_method_vectors.py --baseline`` from the code before this item changed any
calculation. Every in-scope default body must still equal them, flag off and flag on.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from .provenance_support import (
    BASELINE_CASES,
    BASELINE_DIR,
    FROZEN_NOW,
    IN_SCOPE_OPERATIONS,
    ITEM_CASES,
    ITEM_FLAGS,
    ITEM_OPERATIONS,
    STATEMENTS_PATH,
    Accounts,
    Case,
    baseline_path,
    build_item_accounts,
    build_tracker_accounts,
    canonical,
    case_clients,
    default_statements,
    run_case,
)

Clients = Callable[[str], TestClient]


@pytest.fixture
def clients(make_app: Callable[..., Any]) -> Iterator[Clients]:
    with case_clients(make_app) as factory:
        yield factory


def _set_flag(client: TestClient, key: str, enabled: bool) -> None:
    from oddvex_api.flags.service import set_flag

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, key, enabled)
        db.commit()


def _assert_matches_baseline(results: dict[str, tuple[int, bytes]]) -> None:
    mismatched = []
    for case in BASELINE_CASES:
        status, content = results[case.name]
        assert status in (200, 201), (case.name, status, content[:300])
        if canonical(case, content) != baseline_path(case).read_bytes():
            mismatched.append(case.name)
    assert mismatched == []


def _run_all(clients: Clients, accounts: Accounts | None = None) -> dict[str, tuple[int, bytes]]:
    if accounts is None:
        accounts = build_tracker_accounts(clients("frozen"))
    return {case.name: run_case(case, clients(case.clock), accounts) for case in BASELINE_CASES}


def test_baseline_covers_every_operation_in_scope() -> None:
    assert {case.operation for case in BASELINE_CASES} == set(IN_SCOPE_OPERATIONS)
    assert len(IN_SCOPE_OPERATIONS) == 21
    assert len({case.name for case in BASELINE_CASES}) == len(BASELINE_CASES)


def test_default_bodies_match_the_baseline(clients: Clients) -> None:
    _assert_matches_baseline(_run_all(clients))


def test_baseline_is_at_most_2_mb() -> None:
    files = list(BASELINE_DIR.glob("*.json"))
    assert len(files) == len(BASELINE_CASES)
    assert sum(path.stat().st_size for path in files) <= 2_000_000


_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")


def test_fixture_times_come_from_the_frozen_clock() -> None:
    """Every time in a tracker body lies between ``FROZEN_NOW`` minus 31 days and
    ``FROZEN_NOW`` (the placeholders aside), so a fixture that falls back to the wall
    clock fails here at once."""
    earliest = FROZEN_NOW - timedelta(days=31)
    for case in BASELINE_CASES:
        if not case.tracker:
            continue
        for text in _TIME.findall(baseline_path(case).read_text()):
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
            assert earliest <= moment <= FROZEN_NOW, (case.name, text)


# ------------------------------------------------------------ database access
def _values(parameters: Any) -> list[str]:
    """The string values bound to one statement (a tuple on SQLite, a dict on psycopg)."""
    if isinstance(parameters, dict):
        parameters = list(parameters.values())
    if not isinstance(parameters, list | tuple):
        return []
    found: list[str] = []
    for value in parameters:
        if isinstance(value, list | tuple | dict):
            found.extend(_values(value))
        elif isinstance(value, str):
            found.append(value)
    return found


class _Statements:
    def __init__(self) -> None:
        self.seen: list[str] = []
        #: The flag keys bound to each ``feature_flags`` SELECT, in order.
        self.flag_keys: list[list[str]] = []

    def __call__(self, conn: Any, cursor: Any, statement: str, parameters: Any, *args: Any) -> None:
        text = " ".join(statement.split()).lower()
        self.seen.append(text)
        if text.startswith("select") and "feature_flags" in text:
            self.flag_keys.append(_values(parameters))

    def flag_reads(self) -> int:
        return sum(1 for s in self.seen if s.startswith("select") and "feature_flags" in s)

    def flag_reads_by_key(self) -> Counter[str]:
        """How many ``feature_flags`` SELECTs bound each flag key so far."""
        return Counter(key for keys in self.flag_keys for key in keys)


def _listen(client: TestClient) -> _Statements:
    recorder = _Statements()
    event.listen(client.app.state.engine, "before_cursor_execute", recorder)  # type: ignore[attr-defined]
    return recorder


_PUBLIC_WITHOUT_DATABASE = {
    "get_event_odds",
    "list_events",
    "get_event",
    "get_event_line_history",
    "list_props",
    "get_player_props",
    "get_player",
    "quant_convert",
    "quant_no_vig",
    "quant_ev",
    "quant_parlay",
    "quant_clv",
}


def _record_reads(clients: Clients, accounts: Accounts) -> dict[str, list[str]]:
    seen: dict[str, list[str]] = {}
    for name, (status, statements) in default_statements(clients, accounts).items():
        assert status == 200, name
        seen[name] = statements
    return seen


def test_default_requests_touch_the_database_as_today(clients: Clients) -> None:
    """Every default read of the baseline cases runs, in order, the SQL it ran before this
    item (recorded from commit 47a07a2 on SQLite by ``scripts/pin_method_vectors.py
    --statements``; compared on SQLite, where the text was recorded). On every dialect: no
    flag read and no record column, and the public answers run no statement."""
    accounts = build_tracker_accounts(clients("frozen"))
    seen = _record_reads(clients, accounts)
    if clients("frozen").app.state.engine.dialect.name == "sqlite":  # type: ignore[attr-defined]
        assert seen == json.loads(STATEMENTS_PATH.read_text())
    by_name = {case.name: case for case in BASELINE_CASES}
    for name, raw in seen.items():
        statements = [s.lower() for s in raw]
        case = by_name[name]
        flag_reads = sum(1 for s in statements if s.startswith("select") and "feature_flags" in s)
        if case.operation in _PUBLIC_WITHOUT_DATABASE:
            assert statements == [], name
        elif case.operation == "list_value":
            assert flag_reads == 1 and len(statements) == 1, name
        elif case.operation == "get_bet_analytics":
            assert flag_reads == 1, name  # its own flag, tracker_analytics
        else:
            assert flag_reads == 0, name
        assert not any("price_record" in s or "settle_record" in s for s in statements), name


def test_the_statements_baseline_cannot_be_recorded_from_the_code_it_checks() -> None:
    """``pin_method_vectors.py --statements`` refuses to run with this checkout's code: the
    file must come from the code before the change, or the test above passes trivially."""
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parent.parent / "scripts" / "pin_method_vectors.py"
    spec = importlib.util.spec_from_file_location("pin_method_vectors", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    before = STATEMENTS_PATH.read_bytes()
    assert "imported from this checkout" in module.statements_source_refusal()
    assert module.main(["--statements"]) == 2
    assert STATEMENTS_PATH.read_bytes() == before


def _writes_flag_reads(clients: Clients) -> dict[str, dict[str, int]]:
    """Per bet write: how many ``feature_flags`` SELECTs it ran, by the flag key bound to
    each (``*`` counts every such SELECT, whatever it bound)."""
    client = clients("frozen")
    recorder = _listen(client)
    counts: dict[str, dict[str, int]] = {}
    original = client.request

    def reads() -> Counter[str]:
        by_key = recorder.flag_reads_by_key()
        by_key["*"] = recorder.flag_reads()
        return by_key

    def counting(method: str, url: str, **kwargs: Any) -> Any:
        before = reads()
        response = original(method, url, **kwargs)
        delta = {key: n for key, n in (reads() - before).items() if n}
        if method.upper() in ("POST", "PATCH") and url.startswith("/v1/bets"):
            kind = (
                "settle_bet"
                if url.endswith("/settle")
                else "auto_settle_bets"
                if url.endswith("/auto-settle")
                else "update_bet"
                if method.upper() == "PATCH"
                else "create_bet"
            )
            counts.setdefault(kind, delta)
            assert counts[kind] == delta, kind
        if url.endswith("/sync"):
            counts["run_sync"] = delta
        return response

    client.request = counting  # type: ignore[method-assign]
    try:
        build_tracker_accounts(client)
    finally:
        del client.request
        event.remove(client.app.state.engine, "before_cursor_execute", recorder)  # type: ignore[attr-defined]
    return counts


def test_bet_writes_read_the_flag_as_specified(clients: Clients) -> None:
    counts = _writes_flag_reads(clients)
    assert set(counts) == {"create_bet", "settle_bet", "update_bet", "auto_settle_bets", "run_sync"}
    for kind, reads in counts.items():
        hook = EXPECTED_HOOK_FLAG_READS.get(kind, 0)
        expected = {"calculation_provenance": EXPECTED_FLAG_READS_PER_WRITE, "*": 0}
        if hook:
            expected["suppression_hook"] = hook
        inbox = EXPECTED_INBOX_FLAG_READS.get(kind, 0)
        if inbox:
            expected["sync_inbox"] = inbox
        tags = EXPECTED_TAGS_FLAG_READS.get(kind, 0)
        if tags:
            expected["bet_tags"] = tags
        expected["*"] = sum(n for key, n in expected.items() if key != "*")
        assert reads == expected, kind


#: Deliberate difference 2 of P0.2: each bet write reads ``calculation_provenance`` once
#: (one single-row ``feature_flags`` SELECT), to know whether to write records. Before P0.2
#: no bet write read a flag.
EXPECTED_FLAG_READS_PER_WRITE = 1

#: P0.6: every notification a write sends goes through the suppression hook first, which
#: reads ``suppression_hook`` once (one single-row SELECT) and, while it is off, nothing
#: else. In these fixtures auto-settle settles one bet (one "bet settled" notification) and
#: a sync sends its one "import finished" notification; the other writes send none.
EXPECTED_HOOK_FLAG_READS = {"auto_settle_bets": 1, "run_sync": 1}

#: F02: an import reads ``sync_inbox`` once (one single-row SELECT) to know whether to
#: record what the source sent and the dates it covered. No other bet write reads it.
EXPECTED_INBOX_FLAG_READS = {"run_sync": 1}

#: F15: an import that added at least one bet reads ``bet_tags`` once (one single-row
#: SELECT) to know whether to apply the account's tag rules to them. No other bet write
#: reads it.
EXPECTED_TAGS_FLAG_READS = {"run_sync": 1}


def test_case_ids_exist_in_the_provider(clients: Clients) -> None:
    client = clients("frozen")
    for case in BASELINE_CASES:
        if case.path.startswith(("/v1/events/", "/v1/players/")):
            assert client.get(case.path.split("?")[0]).status_code == 200, case.path
    assert json.loads(baseline_path(_case("value_frozen")).read_bytes())["rows"]
    assert json.loads(baseline_path(_case("value_later")).read_bytes())["rows"]


def _case(name: str) -> Case:
    return next(case for case in BASELINE_CASES if case.name == name)


# ------------------------------------------------------- the parameter, flag off
def test_parameter_is_refused_while_the_flag_is_off(clients: Clients) -> None:
    """Deliberate difference 1 of P0.2: ``provenance=true`` answers 404 while the flag is
    off, on all 21 operations, where before P0.2 it was ignored. An unauthenticated tracker
    request still answers 401 first."""
    accounts = build_tracker_accounts(clients("frozen"))
    refused: set[str] = set()
    for case in BASELINE_CASES:
        if case.captured is not None:
            continue
        status, content = run_case(case, clients(case.clock), accounts, {"provenance": "true"})
        assert status == 404, (case.name, status)
        error = json.loads(content)["error"]
        assert error["code"] == "feature_disabled"
        assert error["details"] == {"flag": "calculation_provenance"}
        refused.add(case.operation)
    client = clients("frozen")
    main = accounts.headers["main"]
    bet = accounts.bets["twenty_legs"]
    query = {"provenance": "true"}
    leg = {"selection": "A", "market": "moneyline", "odds": -110}
    writes = {
        "create_bet": (
            "POST",
            "/v1/bets",
            {"bet_type": "straight", "legs": [leg], "stake": 1, "sportsbook": "Kestrel Bets"},
        ),
        "update_bet": ("PATCH", f"/v1/bets/{bet}", {"notes": "x"}),
        "settle_bet": ("POST", f"/v1/bets/{bet}/settle", {"result": "won"}),
        "auto_settle_bets": ("POST", "/v1/bets/auto-settle", None),
    }
    for operation, (method, path, body) in writes.items():
        response = client.request(method, path, json=body, params=query, headers=main)
        assert response.status_code == 404, (operation, response.text)
        refused.add(operation)
    assert refused == set(IN_SCOPE_OPERATIONS)
    # Nothing was written by the refused writes.
    after = client.get(f"/v1/bets/{bet}", headers=main).json()
    assert after["status"] == "pending" and after["notes"] == "edited"
    for path in ("/v1/bets", f"/v1/bets/{bet}", "/v1/bets/summary"):
        assert client.get(path, params=query).status_code == 401, path


def test_item_operations_refuse_the_parameter_while_the_flag_is_off(clients: Clients) -> None:
    """The same rule for the operations feature items added to the scope (``ITEM_CASES``):
    with their own flags on and ``calculation_provenance`` off, ``provenance=true`` answers
    404 naming ``calculation_provenance``, and the same request without it answers 200."""
    for clock in {case.clock for case in ITEM_CASES}:
        for key in ITEM_FLAGS:
            _set_flag(clients(clock), key, True)
    accounts = build_tracker_accounts(clients("frozen"))
    # The accounts the later items' cases sign in as (F03's "leak"), as the done-when
    # module builds them.
    build_item_accounts(clients("frozen"), accounts)
    refused: set[str] = set()
    for case in ITEM_CASES:
        status, content = run_case(case, clients(case.clock), accounts, {"provenance": "true"})
        assert status == 404, (case.name, status, content)
        error = json.loads(content)["error"]
        assert error["code"] == "feature_disabled"
        assert error["details"] == {"flag": "calculation_provenance"}
        status, content = run_case(case, clients(case.clock), accounts)
        assert status == 200, (case.name, status, content)
        refused.add(case.operation)
    # F09's and F10's cases add members to operations P0.2's scope already held.
    assert refused - set(IN_SCOPE_OPERATIONS) == set(ITEM_OPERATIONS)


def test_free_plan_gets_provenance_with_premium_gating_on(clients: Clients) -> None:
    """Safety and honesty features are free: no entitlement gates provenance."""
    client = clients("frozen")
    _set_flag(client, "calculation_provenance", True)
    _set_flag(client, "premium_gating", True)
    accounts = build_tracker_accounts(client, sync=False)
    main = accounts.headers["main"]
    assert client.get("/v1/me", headers=main).json()["plan"] == "free"
    for path in (f"/v1/bets/{accounts.bets['single_won']}", "/v1/bets/summary", "/v1/props"):
        response = client.get(path, params={"provenance": "true"}, headers=main)
        assert response.status_code == 200, (path, response.text)
        body = response.json()
        first = body[0] if isinstance(body, list) else body
        assert "provenance" in first, path


def test_carrier_schema_keeps_a_typed_optional_provenance_property(clients: Clients) -> None:
    doc = clients("frozen").app.openapi()  # type: ignore[attr-defined]
    schemas = doc["components"]["schemas"]
    #: F07's request body sends a provenance object back: required there, not a carrier.
    requests = {"ExplainRequest"}
    for name in requests:
        assert (
            schemas[name]["properties"]["provenance"]["$ref"]
            == "#/components/schemas/ProvenanceOut"
        )
        assert "provenance" in schemas[name]["required"]
    carriers = [
        n
        for n, s in schemas.items()
        if "provenance" in s.get("properties", {}) and n not in requests
    ]
    assert len(carriers) >= 15
    for name in carriers:
        prop = schemas[name]["properties"]["provenance"]
        assert prop["anyOf"] == [{"$ref": "#/components/schemas/ProvenanceOut"}, {"type": "null"}]
        assert "provenance" not in schemas[name].get("required", [])
    assert set(schemas["ProvenanceOut"]["required"]) == {"as_of", "inputs", "calls", "fields"}
