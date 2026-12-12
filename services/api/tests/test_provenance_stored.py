"""P0.2: the numbers OddVex stores (a bet's price when priced from its legs, its payout and
its profit) are stored with the record of the computation that wrote them, in the same row
and the same assignment, and a record is claimed only when it still describes the row.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from oddvex_api.db import Bet
from oddvex_api.provenance import registry
from oddvex_api.provenance.replay import CannotReproduce, extract, plain, reproduce, same

from .conftest import auth_headers
from .provenance_support import set_flag_on

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"
PROVENANCE = {"provenance": "true"}
STORED_FIELDS = (
    "combined_price",
    "combined_decimal_odds",
    "potential_payout",
    "potential_profit",
    "payout",
    "profit",
)
_WRITERS = {
    ("bets/service.py", "_apply_price"),
    # ``settle`` = ``work_out_settlement`` + ``write_settlement`` (F04 split it so Today can
    # ask auto-settle's question without writing); the assignment is in the second half.
    ("bets/service.py", "write_settlement"),
    ("sync/service.py", "_to_bet"),
    # F02 sync inbox: a confirmed correction writes the outputs of the registered
    # ``tracker.imported_settlement`` with its record in one assignment (otherwise it goes
    # through ``settle`` above); its undo puts the stored values and their record back
    # verbatim in one assignment; ``capture.record`` writes ``sync_source_records.payout``,
    # the source's amount as sent, which is not a bet column and no OddVex calculation.
    ("inbox/corrections.py", "_correct_grading"),
    ("inbox/corrections.py", "_revert_grading"),
    ("inbox/capture.py", "record"),
    # F02: undoing a duplicate removal inserts the removed bet again with ``Bet(**values)``,
    # every column as it was stored (payout, profit and both records together, verbatim).
    # A ``**`` keyword has no name, so the walk below counts any ``Bet(**...)``, and any
    # ``.values(**...)`` on a statement that names ``Bet``, as a writer: no unnamed write
    # to a bet can be missed.
    ("inbox/corrections.py", "_revert_duplicate"),
    # F15 bet tags: the CSV import builds a bet directly, as ``sync/service._to_bet`` does:
    # its price from ``price_from_legs`` with that record (or the file's own price with no
    # record, ``odds_source: override``), and payout, profit and record from the registered
    # ``tracker.imported_settlement`` in one assignment.
    ("bettags/csvio.py", "_row_to_bet"),
}
_NAMES = {"odds_decimal", "payout", "profit", "price_record", "settle_record"}


# ----------------------------------------------------------- one writer each
def test_stored_numbers_have_one_writer() -> None:
    """Every assignment in ``src/`` to a bet's price, payout, profit or record (attribute
    assignments, ``setattr``, ``Bet(...)`` keywords, ``update(...).values(...)``, and any
    ``**`` unpacking into a ``Bet(...)`` or a statement on ``Bet``, whose names cannot be
    read) is inside
    one of the three writers, which set the record in the same assignment."""
    found: set[tuple[str, str | None]] = set()
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC).as_posix()
        tree = ast.parse(path.read_text())
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

        def function(node: ast.AST, parents: dict[ast.AST, ast.AST] = parents) -> str | None:
            while node in parents:
                node = parents[node]
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    return node.name
            return None

        for node in ast.walk(tree):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AugAssign | ast.AnnAssign):
                targets = [node.target]
            for target in targets:
                for item in target.elts if isinstance(target, ast.Tuple) else [target]:
                    if isinstance(item, ast.Attribute) and item.attr in _NAMES:
                        owner = ast.unparse(item.value)
                        if item.attr != "odds_decimal" or "leg" not in owner:
                            found.add((relative, function(node)))
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                keywords = {k.arg for k in node.keywords} & _NAMES
                unpacked = any(k.arg is None for k in node.keywords) and (
                    name == "Bet" or "Bet" in name.replace("BetLeg", "")
                )
                if name == "setattr" and any(
                    isinstance(a, ast.Constant) and a.value in _NAMES for a in node.args
                ):
                    found.add((relative, function(node)))
                if (name == "Bet" or name.endswith(".values")) and (keywords or unpacked):
                    found.add((relative, function(node)))
    assert found == _WRITERS


# ------------------------------------------------------------------ helpers
@pytest.fixture
def flagged(client: TestClient) -> TestClient:
    set_flag_on(client)
    return client


def _bet(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    payload = {
        "bet_type": "straight",
        "legs": [{"selection": "A", "market": "moneyline", "odds": -110}],
        "stake": 50,
        "sportsbook": "Kestrel Bets",
        "placed_at": "2026-03-01T12:00:00Z",
        **body,
    }
    response = client.post("/v1/bets", json=payload, headers=headers, params=PROVENANCE)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _settle(
    client: TestClient, headers: dict[str, str], bet_id: str, params: Any = None, **body: Any
) -> dict[str, Any]:
    response = client.post(
        f"/v1/bets/{bet_id}/settle",
        json={"settled_at": "2026-03-02T12:00:00Z", **body},
        headers=headers,
        params=PROVENANCE if params is None else params,
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _records(client: TestClient, bet_id: str) -> tuple[Any, Any]:
    from sqlalchemy.orm import undefer

    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        bet = db.scalar(
            select(Bet)
            .where(Bet.id == bet_id)
            .options(undefer(Bet.price_record), undefer(Bet.settle_record))
        )
        assert bet is not None
        return bet.price_record, bet.settle_record


def _reproduces(body: dict[str, Any]) -> None:
    prov = json.loads(json.dumps(body["provenance"]))
    carrier = {k: v for k, v in body.items() if k != "provenance"}
    for path, value in reproduce(prov).items():
        assert same(value, extract(plain(carrier), path)), path


def _stored_call(body: dict[str, Any], method: str) -> dict[str, Any]:
    return next(c for c in body["provenance"]["calls"] if c["method"] == method)


# ------------------------------------------------------------ settle paths
@pytest.mark.parametrize(
    ("legs", "body", "method", "payout"),
    [
        ([-110], {"result": "won"}, "tracker.settle_single", "95.45"),
        ([-110], {"result": "lost"}, "tracker.settle_single", "0.00"),
        ([-110], {"result": "push"}, "tracker.settle_single", "50.00"),
        ([-110], {"result": "void"}, "tracker.settle_single", "50.00"),
        ([-110], {"result": "half_won"}, "tracker.settle_single", "72.73"),
        ([-110], {"result": "cashout", "cashout_amount": 31.4}, "tracker.settle_single", "31.40"),
        ([-110, 150], {"legs": ["won", "won"]}, "tracker.settle_parlay", "238.64"),
        ([-110, 150], {"result": "won", "odds": "+600"}, "tracker.settle_single", "350.00"),
    ],
)
def test_each_settlement_writes_its_record_with_the_request_clock(
    flagged: TestClient, legs: list[int], body: dict[str, Any], method: str, payout: str
) -> None:
    headers = auth_headers(flagged)
    request = dict(body)
    extra: dict[str, Any] = {}
    if "odds" in request:
        extra["odds"] = request.pop("odds")
        extra["bet_type"] = "sgp"
    created = _bet(
        flagged,
        headers,
        legs=[{"selection": f"L{i}", "market": "moneyline", "odds": o} for i, o in enumerate(legs)],
        bet_type=extra.pop("bet_type", "straight" if len(legs) == 1 else "parlay"),
        **extra,
    )
    if "legs" in request:
        request = {
            "leg_results": [
                {"leg_id": leg["id"], "result": result}
                for leg, result in zip(created["legs"], request.pop("legs"), strict=True)
            ]
        }
    settled = _settle(flagged, headers, created["id"], **request)
    price_record, settle_record = _records(flagged, created["id"])
    assert settle_record["method"] == method
    assert settle_record["computed_at"] == "2026-03-14T19:30:00Z"  # FROZEN_NOW
    assert settle_record["outputs"]["payout"] == payout
    # Only column values: the outputs are exactly what the row holds, as text.
    assert set(settle_record["outputs"]) == {"result", "payout", "profit"}
    assert all(isinstance(v, str) for v in settle_record["outputs"].values())
    assert (price_record is None) == ("odds" in body)
    call = _stored_call(settled, method)
    assert call["as_of"] == "2026-03-14T19:30:00Z"
    money = _stored_call(settled, "tracker.shown_money")
    index = settled["provenance"]["calls"].index(call)
    assert money["links"] == {"payout": [index, "payout"], "profit": [index, "profit"]}
    _reproduces(settled)
    again = flagged.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE)
    _reproduces(again.json())


_LEG_STATES = (None, "won", "lost", "push", "void", "half_won", "half_lost")


@pytest.mark.parametrize("own_price", [False, True], ids=["priced_from_legs", "own_price"])
def test_every_accepted_settlement_verifies_against_the_record_it_just_wrote(
    flagged: TestClient, own_price: bool
) -> None:
    """The writer and the checker agree on every state a leg can be left in: for every
    combination of leg results the API accepts on a two-leg parlay (a leg left out stays
    unresulted), the payout and profit just written are explained by their record, in the
    settle answer and in every later read, and reproduce from it."""
    headers = auth_headers(flagged)
    accepted = partial = 0
    for first in _LEG_STATES:
        for second in _LEG_STATES:
            if first is None and second is None:
                continue
            extra: dict[str, Any] = {"bet_type": "sgp", "odds": "+600"} if own_price else {}
            created = _bet(
                flagged,
                headers,
                legs=[
                    {"selection": "A", "market": "moneyline", "odds": -110},
                    {"selection": "B", "market": "moneyline", "odds": 150},
                ],
                stake=10,
                **({"bet_type": "parlay"} | extra),
            )
            leg_results = [
                {"leg_id": leg["id"], "result": state}
                for leg, state in zip(created["legs"], (first, second), strict=True)
                if state is not None
            ]
            response = flagged.post(
                f"/v1/bets/{created['id']}/settle",
                json={"settled_at": "2026-03-02T12:00:00Z", "leg_results": leg_results},
                headers=headers,
                params=PROVENANCE,
            )
            if response.status_code == 422:
                continue
            assert response.status_code == 200, response.text
            accepted += 1
            partial += None in (first, second)
            case = f"{first}/{second}"
            for body in (
                response.json(),
                flagged.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE).json(),
            ):
                fields = body["provenance"]["fields"]
                assert "unrecorded" not in fields["payout"], (case, fields["payout"])
                assert "unrecorded" not in fields["profit"], (case, fields["profit"])
                _reproduces(body)
    # Priced from its legs: the 36 fully graded pairs and the two where a lost leg settles
    # the parlay with the other leg unresulted. With its own price: a lost leg (13 pairs,
    # two of them partial) or every leg won.
    assert accepted == (14 if own_price else 38)
    assert partial == 2


def _parlay(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    return _bet(
        client,
        headers,
        bet_type="parlay",
        legs=[
            {"selection": "A", "market": "moneyline", "odds": -110},
            {"selection": "B", "market": "moneyline", "odds": 150},
        ],
    )


def _markers(client: TestClient, headers: dict[str, str], bet_id: str) -> dict[str, str]:
    body = client.get(f"/v1/bets/{bet_id}", headers=headers, params=PROVENANCE).json()
    return {
        path: field["unrecorded"]
        for path, field in body["provenance"]["fields"].items()
        if "unrecorded" in field
    }


def test_a_price_record_whose_leg_prices_were_swapped_in_the_row_is_not_claimed(
    flagged: TestClient,
) -> None:
    """What an older release editing the legs could leave: the two leg prices swapped in
    the row. The product, so the stored price, is unchanged and the record still reruns to
    it, but its leg prices are no longer the row's, leg by leg, so it is not claimed."""
    from oddvex_api.db import BetLeg

    headers = auth_headers(flagged)
    created = _parlay(flagged, headers)
    assert _markers(flagged, headers, created["id"]) == {}
    first, second = created["legs"]
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        prices = {
            leg.id: leg.odds_decimal
            for leg in db.scalars(select(BetLeg).where(BetLeg.bet_id == created["id"]))
        }
        db.execute(
            update(BetLeg).where(BetLeg.id == first["id"]).values(odds_decimal=prices[second["id"]])
        )
        db.execute(
            update(BetLeg).where(BetLeg.id == second["id"]).values(odds_decimal=prices[first["id"]])
        )
        db.commit()
    assert _markers(flagged, headers, created["id"]) == dict.fromkeys(
        STORED_FIELDS[:4], "stored_value_differs"
    )


def test_a_settle_record_whose_row_stake_was_changed_is_not_claimed(flagged: TestClient) -> None:
    """What an older release editing a settled bet's stake could leave: the stake changed,
    the payout and profit (and the record, which reruns to them) untouched. The record no
    longer describes the row, so the payout and profit are not claimed."""
    headers = auth_headers(flagged)
    created = _bet(flagged, headers)
    _settle(flagged, headers, created["id"], result="won")
    assert _markers(flagged, headers, created["id"]) == {}
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(update(Bet).where(Bet.id == created["id"]).values(stake=60))
        db.commit()
    assert _markers(flagged, headers, created["id"]) == {
        "payout": "stored_value_differs",
        "profit": "stored_value_differs",
    }


def test_a_resettle_rewrites_the_record_and_with_the_flag_off_clears_it(
    flagged: TestClient,
) -> None:
    from oddvex_api.flags.service import set_flag

    headers = auth_headers(flagged)
    created = _bet(flagged, headers)
    _settle(flagged, headers, created["id"], result="won")
    assert _records(flagged, created["id"])[1]["outputs"]["result"] == "won"
    _settle(flagged, headers, created["id"], result="lost")
    assert _records(flagged, created["id"])[1]["outputs"]["result"] == "lost"
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, "calculation_provenance", False)
        db.commit()
    _settle(flagged, headers, created["id"], params={}, result="won")
    price_record, settle_record = _records(flagged, created["id"])
    assert settle_record is None
    assert price_record is not None  # the price was not rewritten


def test_an_imported_settlement_records_the_amount_to_the_cent() -> None:
    """A sync provider may send an amount with many decimals: the record holds it to the
    cent, as the method takes it, so the record stays within its stated size."""
    from datetime import UTC, datetime
    from decimal import Decimal

    from oddvex_api.db import SyncConnection
    from oddvex_api.provenance.records import Recorder
    from oddvex_api.sync.base import ExternalBet, ExternalLeg
    from oddvex_api.sync.service import _to_bet

    when = datetime(2026, 3, 1, tzinfo=UTC)
    external = ExternalBet(
        external_bet_id="long-amount",
        bet_type="straight",
        sportsbook="Kestrel Bets",
        stake=Decimal("10"),
        placed_at=when,
        legs=(ExternalLeg(selection="A", market="moneyline", odds_decimal=Decimal("2.0")),),
        result="won",
        payout=Decimal("19.995000000000000000000000001"),
        settled_at=when,
    )
    connection = SyncConnection(id="c" * 32, user_id="u" * 32, provider="mock")
    bet = _to_bet("u" * 32, connection, external, record=Recorder(when))
    record = bet.settle_record
    assert record is not None
    assert record["inputs"] == {"stake": "10.00", "payout": "20.00", "result": "won"}
    assert record["outputs"] == {"result": "won", "payout": "20.00", "profit": "10.00"}
    assert len(json.dumps(record, separators=(",", ":"))) < 1198


# ---------------------------------------------------- the legacy fixture
def test_legacy_fixture_has_exactly_its_markers(client: TestClient) -> None:
    """A bet written while the flag was off carries ``method_not_recorded`` on its six
    stored fields; a recorded bet whose payout was then changed in the database carries
    ``stored_value_differs`` on its payout and profit, and nothing else."""
    headers = auth_headers(client)
    legacy = client.post(
        "/v1/bets",
        json={
            "bet_type": "straight",
            "legs": [{"selection": "A", "market": "moneyline", "odds": -110}],
            "stake": 50,
            "sportsbook": "Kestrel Bets",
            "placed_at": "2026-03-01T12:00:00Z",
        },
        headers=headers,
    ).json()
    _settle(client, headers, legacy["id"], params={}, result="won")
    set_flag_on(client)
    edited = _bet(client, headers)
    _settle(client, headers, edited["id"], result="won")
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(update(Bet).where(Bet.id == edited["id"]).values(payout=99.99))
        db.commit()

    def markers(bet_id: str) -> dict[str, str]:
        body = client.get(f"/v1/bets/{bet_id}", headers=headers, params=PROVENANCE).json()
        return {
            path: field["unrecorded"]
            for path, field in body["provenance"]["fields"].items()
            if "unrecorded" in field
        }

    assert markers(legacy["id"]) == dict.fromkeys(STORED_FIELDS, "method_not_recorded")
    assert markers(edited["id"]) == {
        "payout": "stored_value_differs",
        "profit": "stored_value_differs",
    }
    body = client.get(f"/v1/bets/{edited['id']}", headers=headers, params=PROVENANCE).json()
    with pytest.raises(CannotReproduce):
        reproduce(body["provenance"])


def test_a_record_left_beside_a_changed_number_is_not_claimed(flagged: TestClient) -> None:
    """What a rollback to a release before P0.2 can leave behind: it re-prices a bet's legs
    without touching the record. The record no longer describes the row, so it is not
    claimed."""
    headers = auth_headers(flagged)
    created = _bet(
        flagged,
        headers,
        bet_type="parlay",
        legs=[
            {"selection": "A", "market": "moneyline", "odds": -110},
            {"selection": "B", "market": "moneyline", "odds": 150},
        ],
    )
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(update(Bet).where(Bet.id == created["id"]).values(odds_decimal=5))
        db.commit()
    body = flagged.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE).json()
    fields = body["provenance"]["fields"]
    for path in STORED_FIELDS[:4]:
        assert fields[path] == {"unrecorded": "stored_value_differs"}, path


# --------------------------------------------- display versions and maximums
def test_a_new_display_version_keeps_old_records_reproducing(flagged: TestClient) -> None:
    from oddvex_api.quant import tracker_bets

    headers = auth_headers(flagged)
    created = _bet(
        flagged,
        headers,
        bet_type="parlay",
        legs=[
            {"selection": "A", "market": "moneyline", "odds": -110},
            {"selection": "B", "market": "moneyline", "odds": 150},
        ],
    )
    current = registry.get("tracker.shown_price")
    newer = registry.Method(
        current.id,
        2,
        tracker_bets.shown_price,
        current.inputs,
        current.outputs,
        current.summary,
        current.sample,
    )
    registry.register(newer)
    try:
        body = flagged.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE).json()
        refs = {(c["method"], c["version"]) for c in body["provenance"]["calls"]}
        assert ("tracker.parlay_price", 1) in refs and ("tracker.shown_price", 2) in refs
        _reproduces(body)
    finally:
        del registry.REGISTRY[("tracker.shown_price", 2)]
        registry.CURRENT["tracker.shown_price"] = 1


def test_maximum_values_verify_on_this_dialect(flagged: TestClient) -> None:
    """The largest stored settle reads back as recorded (SQLite reads ``Numeric`` through a
    float), on whichever database the suite runs: SQLite, and PostgreSQL in CI."""
    headers = auth_headers(flagged)
    created = _bet(
        flagged,
        headers,
        legs=[{"selection": "A", "market": "moneyline", "odds": 1000000, "odds_format": "decimal"}],
        stake=999999.99,
    )
    settled = _settle(flagged, headers, created["id"], result="won")
    assert settled["payout"] == 999999990000.0
    body = flagged.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE).json()
    assert not any("unrecorded" in f for f in body["provenance"]["fields"].values())
    _reproduces(body)


def test_summary_facts_match_each_bet_s_own_provenance(flagged: TestClient) -> None:
    headers = auth_headers(flagged)
    for odds, result in ((-110, "won"), (150, "lost")):
        created = _bet(
            flagged,
            headers,
            legs=[{"selection": "A", "market": "moneyline", "odds": odds, "closing_odds": -120}],
        )
        _settle(flagged, headers, created["id"], result=result)
    summary = flagged.get("/v1/bets/summary", headers=headers, params=PROVENANCE).json()
    facts = summary["provenance"]["inputs"]["facts"]
    assert len(facts) == 2
    for line in facts:
        bet = flagged.get(f"/v1/bets/{line[0]}", headers=headers, params=PROVENANCE).json()
        assert line[12] == bet["clv"]
        assert float(line[7]) == bet["profit"]


# ------------------------------------------------------------------ export
def test_the_export_carries_the_records_verbatim_and_never_provenance(
    flagged: TestClient,
) -> None:
    from oddvex_api.flags.service import set_flag

    headers = auth_headers(flagged)
    recorded = _bet(flagged, headers)
    _settle(flagged, headers, recorded["id"], result="won")
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        set_flag(db, "calculation_provenance", False)
        db.commit()
    plain_bet = flagged.post(
        "/v1/bets",
        json={
            "bet_type": "straight",
            "legs": [{"selection": "B", "market": "moneyline", "odds": 120}],
            "stake": 10,
            "sportsbook": "Northline",
            "placed_at": "2026-03-03T12:00:00Z",
        },
        headers=headers,
    ).json()
    exported = flagged.get("/v1/me/export", headers=headers)
    assert exported.status_code == 200
    bets = {bet["id"]: bet for bet in exported.json()["bets"]}
    price_record, settle_record = _records(flagged, recorded["id"])
    assert bets[recorded["id"]]["stored_records"] == {
        "price": price_record,
        "settle": settle_record,
    }
    assert "stored_records" not in bets[plain_bet["id"]]
    assert all("provenance" not in bet for bet in bets.values())
    with flagged.app.state.session_factory() as db:  # type: ignore[attr-defined]
        from oddvex_api.bets.service import bet_json

        row = db.get(Bet, plain_bet["id"])
        assert row is not None
        assert bets[plain_bet["id"]] == json.loads(bet_json(row))
        assert db.execute(text("SELECT count(*) FROM bets")).scalar() == 2
