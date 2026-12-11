"""F05 Records Pack & Tax Center: one test per "Done when" clause.

"Done when a fixture year reconciles to the cent against a seeded statement, missing
periods are flagged, the estimate matches three worked examples, and the export opens."

Synthetic fixtures only (``data/fixtures/records``: fictional sportsbooks "Fixture Book
A" and "Fixture Book B"); every app runs on a fixed clock; nothing sleeps.
"""

from __future__ import annotations

import base64
import csv
import io
import re
from collections import defaultdict
from decimal import Decimal

import pypdf  # a development dependency: without it this module fails, it never skips
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.db import Bet
from oddvex_api.records import export, pdf, tax_rules
from oddvex_api.records.schemas import TaxYearReportOut

from .conftest import AppFactory
from .records_support import (
    ESTIMATES,
    EXPECTED,
    MID_2026,
    NEW_YEAR_2027,
    STATEMENT_MAY_DEC,
    STATEMENT_PER_DAY,
    STATEMENT_Q1,
    A,
    B,
    Headers,
    account,
    enable,
    import_file,
    records_client,
    report,
    seed_bets,
    seed_tracker,
    simple_bet,
)

_MONEY = ("winnings", "losses", "net")


def _book(body: dict, name: str) -> dict:
    (found,) = [b for b in body["by_sportsbook"] if b["sportsbook"] == name]
    return found


@pytest.fixture
def year_client(make_app: AppFactory):  # type: ignore[no-untyped-def]
    with records_client(make_app, NEW_YEAR_2027) as client:
        yield client


def _seeded(client: TestClient, *statements: tuple[str, dict]) -> Headers:
    headers, user_id = account(client)
    seed_tracker(client, user_id)
    for name, body in statements:
        import_file(client, headers, name, body)
    return headers


_BOTH_A = (
    ("statement_a_2026_q1.csv", STATEMENT_Q1),
    ("statement_a_2026_may_dec.csv", STATEMENT_MAY_DEC),
)


# ------------------------------------------------- 1. reconciles to the cent
def test_fixture_year_reconciles_to_the_cent(year_client: TestClient) -> None:
    headers = _seeded(year_client, *_BOTH_A)
    body = report(year_client, headers)

    expected_a = EXPECTED["by_sportsbook"][A]
    book = _book(body, A)
    assert book["status"] == "match"
    assert book["covered_days"] == expected_a["covered_days"] == 335
    for name in _MONEY:
        # The statement and the tracker agree as identical two-place strings ...
        assert book[f"statement_{name}"] == book[f"tracker_covered_{name}"]
        # ... and both equal the hand-summed figures.
        assert book[f"tracker_covered_{name}"] == expected_a["tracker_covered"][name]
        assert book[name] == expected_a[name]
        assert book[f"difference_{name}"] == "0.00"
    assert book["statement_wagers"] == expected_a["tracker_covered"]["wagers"]
    covered = [d for d in body["days"] if d["sportsbook"] == A and d["covered"]]
    assert covered and all(d["status"] == "match" for d in covered)

    # Totals and every day cell, the three year-boundary bets included.
    totals = {k: v for k, v in EXPECTED["totals"].items() if k != "working"}
    assert body["totals"] == totals
    got = [
        {k: d[k] for k in ("sportsbook", "date", "wagers", "winnings", "losses", "net", "covered")}
        for d in body["days"]
    ]
    assert got == EXPECTED["days"]
    dates = {(d["sportsbook"], d["date"]) for d in body["days"]}
    assert (A, "2026-01-01") in dates and (A, "2026-12-31") in dates
    # The float-drift day: ten profits of 0.10 and 0.20 sum to exactly 1.50.
    (drift,) = [d for d in body["days"] if d["date"] == "2026-07-04"]
    assert (drift["wagers"], drift["winnings"], drift["statement_winnings"]) == (10, "1.50", "1.50")


def test_fixture_year_reconciles_a_daily_net_statement_on_its_own(
    year_client: TestClient,
) -> None:
    """A statement that lists each day's net as one line (``statement_a_2026_per_day_net.csv``,
    January to March) has fewer lines and other winnings and losses than the tracker on a
    day with a win and a loss: its own figures are read from it, and its net reconciles to
    the cent."""
    headers = _seeded(
        year_client,
        ("statement_a_2026_per_day_net.csv", STATEMENT_PER_DAY),
        ("statement_a_2026_may_dec.csv", STATEMENT_MAY_DEC),
    )
    body = report(year_client, headers)
    (day,) = [d for d in body["days"] if d["sportsbook"] == A and d["date"] == "2026-01-03"]
    assert (day["wagers"], day["winnings"], day["losses"], day["net"]) == (
        2,
        "45.45",
        "20.00",
        "25.45",
    )
    assert (
        day["statement_wagers"],
        day["statement_winnings"],
        day["statement_losses"],
        day["statement_net"],
    ) == (1, "25.45", "0.00", "25.45")
    assert day["status"] == "net_matches"
    book = _book(body, A)
    assert book["status"] == "net_matches"
    assert book["difference_net"] == "0.00"
    assert (book["difference_winnings"], book["difference_losses"]) == ("-20.00", "-20.00")
    assert book["statement_net"] == book["tracker_covered_net"]
    assert book["statement_wagers"] < EXPECTED["by_sportsbook"][A]["tracker_covered"]["wagers"]


def test_fixture_year_detects_one_cent(year_client: TestClient) -> None:
    headers = _seeded(
        year_client,
        ("statement_a_2026_q1_off_by_one_cent.csv", STATEMENT_Q1),
        ("statement_a_2026_may_dec.csv", STATEMENT_MAY_DEC),
    )
    body = report(year_client, headers)
    differing = [d for d in body["days"] if d["status"] == "differs"]
    assert [(d["sportsbook"], d["date"]) for d in differing] == [(A, "2026-03-14")]
    assert differing[0]["statement_net"] == "6.18" and differing[0]["net"] == "6.17"
    book = _book(body, A)
    assert book["status"] == "differs"
    assert book["difference_net"] == "0.01" and book["difference_winnings"] == "0.01"


# ------------------------------------------------- 2. missing periods are flagged
def _periods(body: dict) -> list[dict]:
    return [
        {k: p[k] for k in ("sportsbook", "start", "end", "days", "wagers")}
        for p in body["missing_periods"]
    ]


def _expected_periods(key: str) -> list[dict]:
    return [{k: p[k] for k in p if k != "working"} for p in EXPECTED[key]]


def test_missing_periods_are_flagged(year_client: TestClient) -> None:
    headers = _seeded(year_client, *_BOTH_A)
    body = report(year_client, headers)
    assert _periods(body) == _expected_periods("missing_periods")
    assert _periods(body) == [
        {"sportsbook": A, "start": "2026-04-01", "end": "2026-04-30", "days": 30, "wagers": 3},
        {"sportsbook": B, "start": "2026-01-01", "end": "2026-12-31", "days": 365, "wagers": 12},
    ]
    assert _book(body, B)["status"] == "no_statement"


def test_missing_periods_are_clipped_to_today(make_app: AppFactory) -> None:
    # The fixture set imported here is statement_a_2026_q1.csv alone: the May to
    # December file ends after this clock's today and the import refuses it.
    with records_client(make_app, MID_2026) as client:
        headers = _seeded(client, ("statement_a_2026_q1.csv", STATEMENT_Q1))
        import_file(client, headers, "statement_a_2026_may_dec.csv", STATEMENT_MAY_DEC, status=422)
        body = report(client, headers)
    assert body["through"] == "2026-06-15"
    assert _periods(body) == _expected_periods("missing_periods_at_2026_06_15")


def test_missing_periods_overlap_is_refused(year_client: TestClient) -> None:
    headers = _seeded(year_client, *_BOTH_A)
    overlapping = {**STATEMENT_Q1, "period_start": "2026-03-15", "period_end": "2026-04-15"}
    response = year_client.post(
        "/v1/records/statements",
        json={**overlapping, "csv": "Date,Net\n03/20/2026,1.00\n"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "statement_overlaps"
    overview = year_client.get("/v1/records", params={"tz": "UTC"}, headers=headers).json()
    assert overview["used"] == {"statements": 2, "rows": 43}


# ------------------------------------------------- 3. three worked examples
@pytest.mark.parametrize("example", ESTIMATES["examples"], ids=lambda e: e["name"])
def test_loss_estimate_matches_three_worked_examples(
    year_client: TestClient, example: dict
) -> None:
    enable(year_client, "tax_estimate")
    headers, user_id = account(year_client)
    seed_bets(
        year_client,
        user_id,
        [
            simple_bet(A, example["winnings"], "2026-05-01T18:00:00Z"),
            simple_bet(A, f"-{example['losses']}", "2026-06-01T18:00:00Z"),
        ],
    )
    estimate = report(year_client, headers)["estimate"]
    assert estimate["status"] == "estimated"
    assert estimate["label"] == "Estimate, not tax advice"
    for key in ("winnings", "losses", "loss_cap", "deductible_estimate", "limited_by"):
        assert estimate[key] == example[key], key
    assert estimate["loss_fraction"] == "0.90"
    assert estimate["wagers"] == 2 and estimate["wagers_without_amount"] == 0
    assert estimate["checked_on"] == tax_rules.RULES[0]["checked_on"]
    assert estimate["as_of"] == "2027-01-02T12:00:00Z"


def test_loss_estimate_is_absent_while_its_flag_is_off(year_client: TestClient) -> None:
    headers, user_id = account(year_client)
    seed_bets(year_client, user_id, [simple_bet(A, "-10.00", "2026-05-01T18:00:00Z")])
    assert report(year_client, headers)["estimate"] is None


def test_loss_estimate_has_no_rule_before_2026(year_client: TestClient) -> None:
    enable(year_client, "tax_estimate")
    headers, user_id = account(year_client)
    seed_bets(year_client, user_id, [simple_bet(A, "-10.00", "2025-05-01T18:00:00Z")])
    estimate = report(year_client, headers, year=2025)["estimate"]
    assert estimate["status"] == "no_rule_for_year"
    assert estimate["losses"] == "10.00" and estimate["wagers"] == 1
    assert estimate["loss_cap"] is None and estimate["deductible_estimate"] is None
    assert tax_rules.RULES == [
        {
            "first_tax_year": 2026,
            "last_tax_year": None,
            "loss_fraction": "0.90",
            "checked_on": "2026-12-03",
            "citation": "26 U.S.C. 165(d), as amended by Public Law 119-21 (2025), section 70114",
        }
    ]


# ------------------------------------------------- 4. the export opens
def _export(client: TestClient, headers: Headers, file_format: str) -> tuple[dict, bytes]:
    response = client.get(
        "/v1/records/tax-years/2026/export",
        params={"tz": "America/New_York", "format": file_format},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body, base64.b64decode(body["content_base64"], validate=True)


def _xref_points_at_every_object(data: bytes) -> None:
    """The cross-reference table, read by hand: ``startxref`` points at it and each entry
    at the first byte of its object (a reader may repair a wrong offset; this does not)."""
    tail = data[data.rindex(b"startxref") :].split()
    start = int(tail[1])
    assert data[start:].startswith(b"xref\n0 ")
    lines = data[start:].split(b"\n")
    count = int(lines[1].split()[1])
    assert lines[2] == b"0000000000 65535 f "
    for number in range(1, count):
        offset = int(lines[2 + number][:10])
        assert data[offset:].startswith(b"%d 0 obj\n" % number), number


def _page_tree_count(data: bytes) -> int:
    """The ``/Count`` of the page tree and the number of page objects, read by hand (a
    reader such as pypdf counts ``/Kids`` and would accept a wrong ``/Count``)."""
    (count,) = re.findall(rb"/Type /Pages /Kids \[[^\]]*\] /Count (\d+)", data)
    assert int(count) == len(re.findall(rb"/Type /Page /", data))
    return int(count)


def _flat(text: str) -> str:
    """Text with every space and line break removed: the PDF wraps long text onto more
    rows, so a test compares characters, which must all be there, in order."""
    return "".join(text.split())


def _assert_whole(text: str, *expected: str) -> None:
    flat = _flat(text)
    missing = [item for item in expected if _flat(item) not in flat]
    assert missing == []


def _pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
    return "\n".join(page.extract_text() for page in reader.pages)


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=\.) ", text) if part]


def test_export_opens(year_client: TestClient) -> None:
    enable(year_client, "tax_estimate")
    headers = _seeded(year_client, *_BOTH_A)
    shown = report(year_client, headers)

    meta, data = _export(year_client, headers, "pdf")
    assert meta["media_type"] == "application/pdf"
    assert meta["filename"] == "oddvex-records-2026.pdf"
    assert data.startswith(b"%PDF-1.4\n")
    _xref_points_at_every_object(data)
    reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
    lines = export.packet_lines(TaxYearReportOut.model_validate(shown))
    assert len(reader.pages) == pdf.page_count(lines) == _page_tree_count(data) >= 2
    text = _pdf_text(data)
    assert "Tax year 2026" in text
    for value in shown["totals"].values():
        assert str(value) in text
    for day in shown["days"]:
        assert day["date"] in text and day["net"] in text
    estimate = shown["estimate"]
    # Every text the packet carries is there whole: the time zone and the through date,
    # every sportsbook, every statement's label and kind in words, the estimate's figures,
    # its rule's citation and last-checked date, and every sentence of its explanation.
    _assert_whole(
        text,
        f"Time zone {shown['time_zone']}",
        f"Missing periods are counted through {shown['through']}.",
        shown["note"],
        export.STATUS_KEY,
        *(book["sportsbook"] for book in shown["by_sportsbook"]),
        *(export.BOOK_STATUS_WORDS[book["status"]] for book in shown["by_sportsbook"]),
        *(st["label"] for st in shown["statements"]),
        *(export.KIND_WORDS[st["kind"]] for st in shown["statements"]),
        "Estimate, not tax advice",
        f"Rule: {estimate['citation']}.",
        f"Rule last checked {estimate['checked_on']}.",
        *_sentences(estimate["explanation"]),
        *(estimate[key] for key in ("winnings", "losses", "loss_cap", "deductible_estimate")),
        f"Limited by {export.LIMITED_BY_WORDS[estimate['limited_by']]}",
    )
    assert estimate["limited_by"] == "losses" and "Limited by the loss cap" in text
    # The day tables print each day's statement net; the packet says where the statement's
    # winnings and losses of each day are.
    _assert_whole(text, "the days CSV also gives its winnings and losses of each day.")
    assert len(shown["statements"]) == 2
    assert "sportsbook_statement" not in text and "not_covered" not in text
    _, again = _export(year_client, headers, "pdf")
    assert again == data

    meta, data = _export(year_client, headers, "csv_days")
    assert meta["media_type"] == "text/csv" and data.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert tuple(rows[0]) == export.DAY_COLUMNS
    assert b"\r\n" in data
    assert len(rows) - 1 == len(shown["days"])
    for row, day in zip(rows[1:], shown["days"], strict=True):
        assert row[2:8] == [
            day["sportsbook"],
            day["date"],
            str(day["wagers"]),
            day["winnings"],
            day["losses"],
            day["net"],
        ]
        assert row[12] == (day["statement_net"] or "") and row[13] == day["status"]

    # The wagers CSV: one row per counted bet, each the stored bet's own amounts, and
    # summed (here, in the test) per sportsbook and day they give the report's day cells.
    meta, data = _export(year_client, headers, "csv_wagers")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert tuple(rows[0]) == export.WAGER_COLUMNS
    assert len(rows) - 1 == shown["totals"]["wagers"] == EXPECTED["bets_counted"] == 58
    with year_client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        stored = {bet.id: bet for bet in db.scalars(select(Bet))}
    sums: dict[tuple[str, str], list[Decimal]] = defaultdict(lambda: [Decimal(0)] * 3)
    for row in rows[1:]:
        bet = stored[row[5]]
        assert (row[4], row[6], row[7]) == (bet.sportsbook, bet.bet_type, bet.result)
        for column, value in ((8, bet.stake), (9, bet.payout), (10, bet.profit)):
            assert (
                re.fullmatch(r"-?[0-9]+\.[0-9]{2}", row[column]) and Decimal(row[column]) == value
            )
        profit = Decimal(row[10])
        cell = sums[(row[4], row[2])]
        cell[0] += 1
        cell[1] += max(profit, Decimal(0))
        cell[2] += max(-profit, Decimal(0))
    expected_days = {
        (d["sportsbook"], d["date"]): [d["wagers"], Decimal(d["winnings"]), Decimal(d["losses"])]
        for d in shown["days"]
        if d["wagers"]
    }
    assert {key: [int(v[0]), v[1], v[2]] for key, v in sums.items()} == expected_days


def test_export_prints_long_names_and_large_amounts_whole(year_client: TestClient) -> None:
    """Two sportsbooks whose 80-character names differ only at the end, a statement label
    of 80 characters in the widest letters, and amounts of up to 16 characters: the packet
    carries every one of them whole, and tells the two books apart."""
    enable(year_client, "tax_estimate")
    headers, user_id = account(year_client)
    prefix = "Borgata Online Sportsbook " + "W" * 52
    first, second = prefix + "01", prefix + "02"
    assert len(first) == 80
    seed_bets(
        year_client,
        user_id,
        [
            simple_bet(first, "-12345678.90", "2026-05-01T18:00:00Z"),
            simple_bet(second, "999999999.99", "2026-05-02T18:00:00Z"),
            simple_bet(second, "-0.01", "2026-05-03T18:00:00Z"),
        ],
    )
    label = "W" * 80
    response = year_client.post(
        "/v1/records/statements",
        json={
            "label": label,
            "kind": "tracker_csv",
            "sportsbook": first,
            "period_start": "2026-05-01",
            "period_end": "2026-05-31",
            "date_format": "iso",
            "columns": {"date": "Date", "profit": "Profit"},
            "csv": "Date,Profit\n2026-05-01,-999999999999.99\n",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    shown = report(year_client, headers)
    _, data = _export(year_client, headers, "pdf")
    _xref_points_at_every_object(data)
    text = _pdf_text(data)
    names = [book["sportsbook"] for book in shown["by_sportsbook"]]
    assert sorted(names) == [first, second]
    money = [
        value
        for book in shown["by_sportsbook"]
        for key, value in book.items()
        if key.endswith(("winnings", "losses", "net"))
    ]
    assert "-12345678.90" in money and "999999999999.99" in money
    _assert_whole(
        text,
        first,
        second,
        f"Days at {first}",
        f"Days at {second}",
        label,
        "Another tracker's export",
        *money,
        *(gap["sportsbook"] for gap in shown["missing_periods"]),
    )
    # Each 16-character amount is on one row: it is in the text as it is, unbroken.
    assert "999999999999.99" in text and "-12345678.90" in text
    # The day tables too: each day's row (the one text line that starts with its date)
    # holds its cells in column order, each unbroken: date, bets, winnings, losses, net,
    # then the statement's lines and net on a covered day, then the status in words.
    text_rows = text.splitlines()
    checked = []
    for day in shown["days"]:
        (row,) = [line for line in text_rows if line.startswith(day["date"] + " ")]
        cells = [day["date"], str(day["wagers"]), day["winnings"], day["losses"], day["net"]]
        if day["covered"]:
            cells += [str(day["statement_wagers"]), day["statement_net"]]
        status = export.DAY_STATUS_WORDS[day["status"]]
        assert row.split() == [*cells, *status.split()], row
        checked += cells
    assert "-999999999999.99" in checked and "12345678.90" in checked
    lines = export.packet_lines(TaxYearReportOut.model_validate(shown))
    assert len(pypdf.PdfReader(io.BytesIO(data)).pages) == pdf.page_count(lines)


def test_export_neutralises_formula_cells(year_client: TestClient) -> None:
    headers, user_id = account(year_client)
    seed_bets(year_client, user_id, [simple_bet("=SUM(A1)", "5.00", "2026-05-01T18:00:00Z")])
    _, data = _export(year_client, headers, "csv_days")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert rows[1][2] == "'=SUM(A1)"
    _, data = _export(year_client, headers, "csv_wagers")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert rows[1][4] == "'=SUM(A1)" and rows[1][10] == "5.00"
