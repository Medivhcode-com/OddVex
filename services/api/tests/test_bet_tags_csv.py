"""Bet tags (F15): the tracker's CSV format, ``oddvex-bets-csv-1``."""

from __future__ import annotations

import csv
import io
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from oddvex_api.bettags import csvio, limits
from oddvex_api.db import Bet

from .bet_tags_support import (
    FIXTURES,
    account,
    build_csv_account,
    csv_rows,
    csv_sync_pages,
    make_tags_app,
    parts,
    set_flags,
    split_records,
)
from .test_provenance_flag import _Statements

SETTLED = {
    "status": "settled",
    "result": "won",
    "payout": "20.00",
    "profit": "10.00",
    "settled_at": "2026-02-02T10:00:00.000000Z",
}


def row(n: int, **cells: str) -> dict[str, Any]:
    return {
        "bet_id": f"r{n:03d}",
        "placed_at": f"2026-02-01T10:{n % 60:02d}:00.000000Z",
        "cells": cells,
    }


@pytest.fixture
def client(make_settings: Any) -> Any:
    app = make_tags_app(make_settings, max_bets_per_user=40)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        yield client


def problems(body: dict[str, Any]) -> list[tuple[int, str, str]]:
    assert body["error"]["code"] == "csv_invalid"
    return [(p["row"], p["column"], p["code"]) for p in body["error"]["details"]["problems"]]


#: Text a spreadsheet may read as a formula: a formula character first, after any leading
#: whitespace, in its ASCII or its full-width form.
_STARTS_LIKE_A_FORMULA = (
    "=SUM(A1)",
    "+1",
    "-EV",
    "@me",
    "\tx",
    "\rx",
    " =SUM(A1)",
    "  +1",
    "\u3000-1",
    "\n@x",
    "\uff1dSUM(A1)",
    "\uff0b1",
    "\uff0dEV",
    "\uff20me",
    " \uff1dx",
)


def test_formula_escaping_both_ways() -> None:
    for text in (*_STARTS_LIKE_A_FORMULA, "'quoted", "'=x", "' =x", "'\uff1dx", "'"):
        assert csvio.escape(text) == "'" + text, text
        assert csvio.unescape(csvio.escape(text)) == text
    for text in ("Own model", "", "a=b", "1'", " x", "a\uff1d"):
        assert csvio.escape(text) == text
        assert csvio.unescape(text) == text


_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_FORMULA_FIRST = "=+-@\t\r\uff1d\uff0b\uff0d\uff20"


def _formula_cells(text: str) -> list[str]:
    """Cells of an export a spreadsheet could read as a formula: a cell that starts with a
    formula character and is not a plain number (a ``'`` in front makes it text)."""
    found = []
    for record in csv.reader(io.StringIO(text.removeprefix(csvio.BOM), newline="")):
        for cell in record:
            start = cell.lstrip()[:1] or cell[:1]
            if start and start in _FORMULA_FIRST and not _NUMBER.fullmatch(cell):
                found.append(cell)
    return found


def test_no_exported_cell_reads_as_a_formula(client: TestClient) -> None:
    """Every text cell is escaped, the ``bet_id`` column included: a file's own id may
    start with ``-``. The import removes the escape, so the round trip keeps the id."""
    golden = (FIXTURES / "csv_expected.csv").read_text(encoding="utf-8", newline="")
    assert _formula_cells(golden) == []
    acct = account(client)
    keys = {"-A1": "-A1", "'-B2": "-B2", "_C3": "_C3", "'D4": None}
    rows = [{"bet_id": key, "placed_at": "2026-02-01T10:00:00.000000Z"} for key in keys]
    refused = acct.import_csv(csv_rows(rows), status=422)
    assert problems(refused) == [(5, "bet_id", "invalid_id")]  # a "'" not before a formula
    assert acct.import_csv(csv_rows(rows[:3]))["imported"] == 3
    assert sorted(b.external_bet_id for b in acct.bet_rows()) == ["-A1", "-B2", "_C3"]
    text = acct.export_csv()
    assert _formula_cells(text) == []
    assert [r.split(",", 1)[0] for r in split_records(text)[1:]] == ["'-A1", "'-B2", "_C3"]
    again = acct.import_csv(text.removeprefix(csvio.BOM))
    assert (again["imported"], again["duplicates"]) == (0, 3)
    # The same key escaped and not escaped is one key within a file.
    twice = [{"bet_id": key, "placed_at": "2026-02-01T10:00:00.000000Z"} for key in ("-E5", "'-E5")]
    assert problems(acct.import_csv(csv_rows(twice), status=422)) == [(3, "bet_id", "repeated_id")]
    # Text that starts like a formula after spaces, or with a full-width formula character,
    # is escaped on the way out and comes back as it was stored.
    texts = {"r101": " =HYPERLINK(1)", "r102": "\uff1dSUM(A1)", "r103": "\u3000\uff0b1"}
    rows = [
        {"bet_id": key, "placed_at": "2026-02-02T10:00:00.000000Z", "cells": {"notes": note}}
        for key, note in texts.items()
    ]
    assert acct.import_csv(csv_rows(rows))["imported"] == 3
    text = acct.export_csv()
    assert _formula_cells(text) == []
    assert acct.import_csv(text.removeprefix(csvio.BOM))["duplicates"] == 6
    stored = {b.external_bet_id: b.notes for b in acct.bet_rows()}
    assert {key: stored[key] for key in texts} == texts


def test_header_problems(client: TestClient) -> None:
    acct = account(client)
    good = csv_rows([row(1)])
    header, rest = good.split("\r\n", 1)
    body = acct.import_csv("extra," + header + ",bet_id\r\n" + rest, status=422)
    assert (1, "extra", "unknown_column") in problems(body)
    assert (1, "bet_id", "repeated_column") in problems(body)
    no_tags = ",".join(c for c in csvio.HEADER if c != "tag_2")
    body = acct.import_csv(no_tags + "\r\n", status=422)
    assert problems(body) == [(1, "tag_5", "columns_out_of_order")]
    assert problems(acct.import_csv("", status=422)) == [(1, "", "no_header")]
    # A file with only the header imports nothing.
    assert acct.import_csv(header + "\r\n")["imported"] == 0


def test_problem_rows_write_nothing_and_count_from_first_row(client: TestClient) -> None:
    acct = account(client)
    rows = [
        row(1),
        row(2, stake="abc"),
        row(3, odds_decimal="2.500000"),  # the legs give 2.0
        row(4, **{**SETTLED, "profit": "9.99"}),
        row(5, notes="=" * 3),
        row(6, result="won"),  # pending with a result
        row(7, leg1_odds_decimal="", leg1_selection=""),
        row(8, sportsbook="x" * 81, notes="n" * 2001),
        row(9, placed_at="yesterday"),
        row(10, bet_type="teaser"),
        row(11, leg2_selection="Second"),  # a leg without a price
        row(12, leg1_outcome_key="home", leg1_market="futures"),
        {"bet_id": "r001", "placed_at": "2026-02-01T11:00:00.000000Z"},
    ]
    rows.append({**row(14), "tags": ["Boost", "BOOST"]})
    # A structured spread or total leg without a line: bet create refuses it, and it could
    # never be graded (``leg_gradeable`` needs the line), so the import refuses it too.
    for n, market, outcome in ((15, "spread", "home"), (16, "total", "over")):
        rows.append(row(n, leg1_event_id="evt-1", leg1_market=market, leg1_outcome_key=outcome))
    body = acct.import_csv(csv_rows(rows), first_row=132, status=422)
    assert problems(body) == [
        (133, "stake", "invalid_number"),
        (134, "odds_decimal", "price_mismatch"),
        (135, "profit", "profit_mismatch"),
        (137, "result", "not_settled"),
        (138, "leg1_odds_decimal", "invalid_leg"),
        (139, "sportsbook", "too_long"),
        (139, "notes", "too_long"),
        (140, "placed_at", "invalid_time"),
        (141, "bet_type", "invalid_value"),
        (142, "leg2_odds_decimal", "invalid_leg"),
        (143, "leg1_outcome_key", "invalid_structured_leg"),
        (144, "bet_id", "repeated_id"),
        (145, "tag_2", "duplicate_tag"),
        (146, "leg1_outcome_key", "invalid_structured_leg"),
        (147, "leg1_outcome_key", "invalid_structured_leg"),
    ]
    assert body["error"]["message"] == "The file has 15 problems. Nothing was imported."
    assert acct.bets() == [] and acct.tags() == [] and acct.links() == {}
    # A NUL anywhere in the body is refused before the file is read.
    nul = acct.import_csv(csv_rows([row(1, notes="bad\u0000note")]), status=422)
    assert nul["error"]["code"] == "validation_error"
    assert acct.bets() == []


def test_hand_written_rows_storage_accepts(client: TestClient) -> None:
    """Rows the request schema of ``POST /v1/bets`` would refuse but storage holds."""
    acct = account(client)
    rows = [
        # Settled without an amount, and without a settled time.
        row(1, status="settled", result="won", payout="", profit="", settled_at=""),
        # A pending structured leg on an event no provider knows: no look-up.
        row(2, leg1_event_id="evt-unknown", leg1_outcome_key="home"),
        # A void with a payout other than the stake.
        row(3, **{**SETTLED, "result": "void", "payout": "9.50", "profit": "-0.50"}),
        # A structured spread leg with its line.
        row(
            4,
            leg1_event_id="evt-unknown",
            leg1_market="spread",
            leg1_outcome_key="home",
            leg1_line="-3.50",
        ),
    ]
    assert acct.import_csv(csv_rows(rows))["imported"] == 4
    stored = {b.external_bet_id: b for b in acct.bet_rows()}
    assert stored["r001"].payout is None and stored["r001"].settled_at is None
    assert stored["r002"].legs[0].event_id == "evt-unknown"
    assert str(stored["r003"].profit) == "-0.50"
    assert str(stored["r004"].legs[0].line) == "-3.50"


def test_import_records_its_calculations_as_a_sync_does(client: TestClient) -> None:
    """P0.2: the import is a bet writer. It reads ``calculation_provenance`` once a request
    and, while it is on, stores the settlement record ``tracker.imported_settlement`` wrote,
    as ``sync/service._to_bet`` does; while it is off it stores none."""
    acct = account(client)
    app = acct.app
    user_id = acct.user_id()
    for on, first in ((True, 1), (False, 2)):
        set_flags(app, calculation_provenance=on)
        recorder = _Statements()
        event.listen(app.state.engine, "before_cursor_execute", recorder)
        try:
            assert acct.import_csv(csv_rows([row(first, **SETTLED)]))["imported"] == 1
        finally:
            event.remove(app.state.engine, "before_cursor_execute", recorder)
        assert recorder.flag_reads_by_key()["calculation_provenance"] == 1
        with app.state.session_factory() as db:
            stored = db.scalars(
                select(Bet).where(Bet.user_id == user_id, Bet.external_bet_id == f"r{first:03d}")
            ).one()
            assert (str(stored.payout), str(stored.profit)) == ("20.00", "10.00")
            record = stored.settle_record
        if on:
            assert record is not None
            assert record["method"] == "tracker.imported_settlement"
            assert record["inputs"] == {"stake": "10.00", "payout": "20.00", "result": "won"}
        else:
            assert record is None


def test_new_tags_count_against_the_allowance(client: TestClient) -> None:
    acct = account(client, plan="free")
    acct.create_tag("Boost")
    file = csv_rows([{**row(1), "tags": ["boost", "A", "B"]}, {**row(2), "tags": ["C"]}])
    body = acct.import_csv(file, status=403)
    assert body["error"]["code"] == "allowance_reached"
    assert acct.bets() == []
    ok = csv_rows([{**row(1), "tags": ["BOOST", "A", "B"]}])
    result = acct.import_csv(ok)
    assert (result["imported"], result["tags_created"], result["tags_linked"]) == (1, 2, 3)
    assert sorted(t["name"] for t in acct.tags()) == ["A", "B", "Boost"]


def test_bet_cap_on_import(client: TestClient) -> None:
    acct = account(client)
    body = acct.import_csv(csv_rows([row(n) for n in range(41)]), status=409)
    assert body["error"]["code"] == "bet_limit_reached"
    assert acct.import_csv(csv_rows([row(n) for n in range(40)]))["imported"] == 40


def test_reimport_adds_tags_to_existing_bets(client: TestClient) -> None:
    acct = account(client)
    acct.import_csv(csv_rows([{**row(1), "tags": ["Boost"]}, row(2)]))
    exported = acct.export_csv()
    reader = list(csv.reader(io.StringIO(exported.removeprefix(csvio.BOM), newline="")))
    header = reader[0]
    reader[2][header.index("tag_1")] = "Hunch"  # added in a spreadsheet
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\r\n").writerows(reader)
    result = acct.import_csv(buffer.getvalue())
    assert (result["imported"], result["duplicates"], result["tags_created"]) == (0, 2, 1)
    assert result["tags_linked_to_duplicates"] == 1
    assert "1 tag" in result["message"]
    bets = {b.external_bet_id: b.id for b in acct.bet_rows()}
    hunch = acct.tag_id("Hunch")
    assert acct.links()[bets["r002"]] == {(hunch, "import")}
    assert len(acct.links()[bets["r001"]]) == 1


def test_reimport_says_which_tags_a_full_bet_did_not_take(client: TestClient) -> None:
    """A bet already in the account that carries 5 tags takes none of the file's: the
    answer counts them and its message says so (the tags themselves are still created)."""
    acct = account(client)
    five = ["A", "B", "C", "D", "E"]
    acct.import_csv(csv_rows([{**row(1), "tags": five}, row(2)]))
    file = csv_rows([{**row(1), "tags": ["F", "G"]}, {**row(2), "tags": ["F"]}])
    result = acct.import_csv(file)
    assert (result["imported"], result["duplicates"], result["tags_created"]) == (0, 2, 2)
    assert (result["tags_linked_to_duplicates"], result["tags_skipped_full"]) == (1, 2)
    assert result["message"] == (
        "Imported 0 bets, skipped 2 already here. Added 1 tag to bets already here. "
        "2 tags not added: a bet carries at most 5."
    )
    bets = {b.external_bet_id: b.id for b in acct.bet_rows()}
    names = {t["id"]: t["name"] for t in acct.tags()}
    assert {names[t] for t, _ in acct.links()[bets["r001"]]} == set(five)
    assert acct.import_csv(file)["tags_skipped_full"] == 2  # F is on r002 already


def test_export_order_is_code_point_and_cursors_are_checked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    acct = account(client)
    same = "2026-02-01T10:00:00.000000Z"
    keys = ["b", "a-1", "A_1", "_x", "Z", "a_1", "B"]
    acct.import_csv(csv_rows([{"bet_id": k, "placed_at": same} for k in keys]))
    monkeypatch.setattr(limits, "EXPORT_PAGE", 2)
    text = acct.export_csv()
    exported = [r.split(",", 1)[0] for r in split_records(text)[1:]]
    assert exported == sorted(keys) == ["A_1", "B", "Z", "_x", "a-1", "a_1", "b"]
    page = acct.call("GET", "/v1/bets/export-csv")
    assert (page["format"], page["rows"], page["filename"]) == (
        "oddvex-bets-csv-1",
        2,
        "oddvex-bets.csv",
    )
    assert page["csv"].startswith(csvio.BOM + "bet_id,placed_at,")
    second = acct.call("GET", "/v1/bets/export-csv", params={"cursor": page["next_cursor"]})
    assert not second["csv"].startswith(csvio.BOM) and second["rows"] == 2
    for cursor in ("x", "2026-13-01T00:00:00.000000Z~a~b", "2026-02-01T10:00:00.000000Z~a b~c"):
        body = acct.call("GET", "/v1/bets/export-csv", 422, params={"cursor": cursor})
        assert body["error"]["code"] == "invalid_cursor"


def test_parts_as_the_web_client_splits_them(make_settings: Any) -> None:
    """The golden export split at every size from 1 to 21 rows imports the same bets."""
    golden = (FIXTURES / "csv_expected.csv").read_text(encoding="utf-8", newline="")
    records = split_records(golden.removeprefix(csvio.BOM))
    assert len(records) == 22 and all(r.endswith("\r\n") for r in records)
    assert any("\n" in r[:-2] for r in records)  # a note with a newline stays one record
    for size in (1, 4, 21):
        chunks = list(parts(golden, size))
        assert sum(len(split_records(c)) - 1 for c, _ in chunks) == 21
        assert [first for _, first in chunks] == list(range(2, 23, size))
    app = make_tags_app(make_settings, pages=csv_sync_pages())
    with TestClient(app) as client:
        set_flags(app, bet_tags=True)
        build_csv_account(account(client))
