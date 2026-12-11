"""F05: the statement parser and writer. One file is all or nothing; the per-account limits
and the overlap rule hold; nothing but the mapped values is kept."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.records import limits, statements
from oddvex_api.records.statements import parse_amount, parse_date

from .conftest import AppFactory
from .records_support import (
    NEW_YEAR_2027,
    STATEMENT_PER_DAY,
    TRACKER_EXPORT_B,
    A,
    B,
    account,
    import_file,
    records_client,
    seed_bets,
    simple_bet,
)

BASE: dict[str, Any] = {
    "label": "Test file",
    "kind": "sportsbook_statement",
    "sportsbook": A,
    "period_start": "2026-01-01",
    "period_end": "2026-01-31",
    "date_format": "iso",
    "columns": {"date": "Date", "profit": "Net"},
}


@pytest.fixture
def client(make_app: AppFactory):  # type: ignore[no-untyped-def]
    with records_client(make_app, NEW_YEAR_2027) as test_client:
        yield test_client


@pytest.fixture
def headers(client: TestClient) -> dict[str, str]:
    return account(client)[0]


def _post(client: TestClient, headers: dict[str, str], csv: str, **body: Any) -> Any:
    return client.post("/v1/records/statements", json={**BASE, **body, "csv": csv}, headers=headers)


def _codes(response: Any) -> list[tuple[Any, Any, str]]:
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "statement_invalid"
    return [(e["row"], e["column"], e["code"]) for e in error["details"]["errors"]]


# ------------------------------------------------------------------ amounts
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("45.45", "45.45"),
        ("$1,100.00", "1100.00"),
        ("(20.00)", "-20.00"),
        ("($12.34)", "-12.34"),
        ("-$5", "-5"),
        ("+7.5", "7.5"),
        ("0", "0"),
        ("1 234.00", "1234.00"),
    ],
)
def test_amounts_read(text: str, value: str) -> None:
    from decimal import Decimal

    parsed, code = parse_amount(text)
    assert code is None and parsed == Decimal(value)


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("1.005", "amount_not_cents"),
        ("12,34.00", "amount_unreadable"),
        ("(5.00", "amount_unreadable"),
        ("-(5.00)", "amount_unreadable"),
        ("abc", "amount_unreadable"),
        ("", "amount_unreadable"),
        ("1e3", "amount_unreadable"),
        ("1000000000000.00", "amount_out_of_range"),
    ],
)
def test_amounts_refused(text: str, code: str) -> None:
    assert parse_amount(text) == (None, code)


def test_dates_read() -> None:
    from datetime import date

    assert parse_date("2026-01-05T23:59:00Z", "iso") == date(2026, 1, 5)
    assert parse_date("1/5/2026 11:00 PM", "us") == date(2026, 1, 5)
    assert parse_date("2026-02-30", "iso") is None
    assert parse_date("05/01/2026", "iso") is None


# ------------------------------------------------------------- error codes
@pytest.mark.parametrize(
    ("csv", "body", "expected"),
    [
        ("", {}, [(None, None, "header_missing")]),
        ("Day,Net\n2026-01-02,1.00\n", {}, [(None, "Date", "header_missing")]),
        ("Date,Net,Net\n2026-01-02,1,2\n", {}, [(None, "Net", "header_duplicate")]),
        (",".join(f"c{n}" for n in range(31)) + "\n", {}, [(1, None, "too_many_columns")]),
        ("Date,Net\n2026-01-02\n", {}, [(2, None, "row_shape")]),
        ('Date,Net\n2026-01-02,"1.00\n', {}, [(2, None, "csv_unreadable")]),
        ("Date,Net\n2026-13-02,1.00\n", {}, [(2, "Date", "date_unreadable")]),
        ("Date,Net\n2026-02-02,1.00\n", {}, [(2, "Date", "date_outside_period")]),
        ("Date,Net\n2026-01-02,one\n", {}, [(2, "Net", "amount_unreadable")]),
        ("Date,Net\n2026-01-02,1.001\n", {}, [(2, "Net", "amount_not_cents")]),
        ("Date,Net\n2026-01-02,1000000000000\n", {}, [(2, "Net", "amount_out_of_range")]),
        (
            "Date,Stake,Payout\n2026-01-02,-1.00,0\n",
            {"columns": {"date": "Date", "stake": "Stake", "payout": "Payout"}},
            [(2, "Stake", "amount_negative")],
        ),
        (
            "Date,Book,Net\n2026-01-02,,1.00\n",
            {
                "sportsbook": None,
                "columns": {"date": "Date", "profit": "Net", "sportsbook": "Book"},
            },
            [(2, "Book", "sportsbook_missing")],
        ),
        (
            "Date,Net\n2026-01-02," + "1" * 201 + "\n",
            {},
            [(2, "Net", "field_too_long"), (2, "Net", "amount_unreadable")],
        ),
    ],
)
def test_each_problem_has_its_code_and_nothing_is_saved(
    client: TestClient, headers: dict[str, str], csv: str, body: dict, expected: list
) -> None:
    assert _codes(_post(client, headers, csv, **body)) == expected
    assert client.get("/v1/records?tz=UTC", headers=headers).json()["used"] == {
        "statements": 0,
        "rows": 0,
    }


def test_one_bad_row_refuses_the_file_and_lists_at_most_20(
    client: TestClient, headers: dict[str, str]
) -> None:
    rows = "".join(f"2026-01-{n % 28 + 1:02d},bad\n" for n in range(25))
    response = _post(client, headers, "Date,Net\n2026-01-01,1.00\n" + rows)
    details = response.json()["error"]["details"]
    assert details["error_count"] == 25 and len(details["errors"]) == 20


def test_a_sportsbook_whose_folded_key_is_too_long_is_refused(
    client: TestClient, headers: dict[str, str]
) -> None:
    # U+FDFA is one character that NFKC turns into 18: 15 of them fold to 270 > 255.
    long_key = "ﷺ" * 15
    response = _post(client, headers, "Date,Net\n2026-01-02,1.00\n", sportsbook=long_key)
    assert _codes(response) == [(None, "sportsbook", "sportsbook_too_long")]
    response = _post(
        client,
        headers,
        f"Date,Book,Net\n2026-01-02,{long_key},1.00\n",
        sportsbook=None,
        columns={"date": "Date", "profit": "Net", "sportsbook": "Book"},
    )
    assert _codes(response) == [(2, "Book", "sportsbook_too_long")]


def test_too_many_rows(client: TestClient, headers: dict[str, str]) -> None:
    rows = "2026-01-02,1\n" * (limits.MAX_ROWS_PER_STATEMENT + 1)
    assert _codes(_post(client, headers, "Date,Net\n" + rows)) == [(2002, None, "too_many_rows")]
    ok = _post(client, headers, "Date,Net\n" + "2026-01-02,1\n" * limits.MAX_ROWS_PER_STATEMENT)
    assert ok.status_code == 201 and ok.json()["rows"] == 2000


def test_too_many_sportsbooks_in_one_file(client: TestClient, headers: dict[str, str]) -> None:
    rows = "".join(f"2026-01-02,Book {n},1\n" for n in range(26))
    response = _post(
        client,
        headers,
        "Date,Book,Net\n" + rows,
        sportsbook=None,
        columns={"date": "Date", "profit": "Net", "sportsbook": "Book"},
    )
    assert _codes(response) == [(None, "sportsbook", "too_many_sportsbooks")]


def _many_books(client: TestClient, headers: dict[str, str], names: list[str]) -> Any:
    rows = "".join(f'2026-01-02,"{name.replace(chr(34), chr(34) * 2)}",1\n' for name in names)
    return _post(
        client,
        headers,
        "Date,Book,Net\n" + rows,
        sportsbook=None,
        columns={"date": "Date", "profit": "Net", "sportsbook": "Book"},
    )


def test_a_files_sportsbooks_are_capped_as_stored(
    client: TestClient, headers: dict[str, str]
) -> None:
    """``books`` is a JSON column written with non-ASCII escaped: 25 names of 80 characters
    in another script would store about 24 KB (100 KB outside the Basic Multilingual
    Plane) for one statement. The stored size is capped; every file of printable ASCII
    names fits under the cap, the widest (quotes and backslashes, escaped as two) too."""
    widest_ascii = [
        "".join(('"', "\\")[(n >> bit) & 1] for bit in range(5)) + "\\" * 75
        for n in range(limits.MAX_BOOKS_PER_STATEMENT)
    ]
    assert all(len(name) == limits.SPORTSBOOK_CHARACTERS for name in widest_ascii)
    books = [[name, name] for name in widest_ascii]
    assert statements.stored_books_size(books) == 8_250 < limits.MAX_BOOKS_JSON_CHARACTERS
    accepted = _many_books(client, headers, widest_ascii)
    assert accepted.status_code == 201, accepted.text
    assert sorted(accepted.json()["sportsbooks"]) == sorted(widest_ascii)

    other, _ = account(client, "script@example.test")
    two_byte = ["é" * 78 + f"{n:02d}" for n in range(limits.MAX_BOOKS_PER_STATEMENT)]
    stored = statements.stored_books_size([[name, name] for name in two_byte])
    assert stored > limits.MAX_BOOKS_JSON_CHARACTERS
    assert _codes(_many_books(client, other, two_byte)) == [
        (None, "sportsbook", "sportsbook_too_long")
    ]
    # Fewer such names fit: the cap is on the whole file, not on one name.
    assert _many_books(client, other, two_byte[:10]).status_code == 201


def test_a_request_over_64_kib_is_413(client: TestClient, headers: dict[str, str]) -> None:
    # Under the 60,000-character field limit, over the body limit once JSON escapes it.
    text = "Date,Net\r\n" + '2026-01-02,"1.00"\r\n' * 3_100
    assert len(text) < limits.MAX_CSV_CHARACTERS
    response = _post(client, headers, text)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    too_long = _post(client, headers, "x" * (limits.MAX_CSV_CHARACTERS + 1))
    assert too_long.status_code in (413, 422)


def test_mapping_and_period_rules(client: TestClient, headers: dict[str, str]) -> None:
    both = _post(
        client,
        headers,
        "Date,Net\n",
        columns={"date": "Date", "profit": "Net", "stake": "Net", "payout": "Net"},
    )
    assert both.status_code == 422 and both.json()["error"]["code"] == "validation_error"
    neither = _post(client, headers, "Date,Net\n", sportsbook=None)
    assert neither.status_code == 422
    backwards = _post(client, headers, "Date,Net\n", period_end="2025-12-01")
    assert backwards.status_code == 422
    future = _post(client, headers, "Date,Net\n", period_end="2027-01-03")
    assert ("period_end", "period_in_future") in [(c, k) for _, c, k in _codes(future)]
    early = _post(client, headers, "Date,Net\n", period_start="1999-12-31")
    assert (None, "period_start", "period_too_early") in _codes(early)
    long = _post(client, headers, "Date,Net\n", period_start="2025-01-01")
    assert (None, "period_end", "period_too_long") in _codes(long)


def test_an_empty_file_says_no_bets_only_for_one_sportsbook(
    client: TestClient, headers: dict[str, str]
) -> None:
    empty = _post(client, headers, "Date,Net\n\n")
    assert empty.status_code == 201 and empty.json()["rows"] == 0
    response = _post(
        client,
        headers,
        "Date,Book,Net\n",
        sportsbook=None,
        period_start="2026-02-01",
        period_end="2026-02-28",
        columns={"date": "Date", "profit": "Net", "sportsbook": "Book"},
    )
    assert response.status_code == 422 and response.json()["error"]["code"] == "statement_empty"


def test_headers_route(client: TestClient, headers: dict[str, str]) -> None:
    response = client.post(
        "/v1/records/statement-headers",
        json={"csv": "﻿ Date ;Ticket; Net \n\n1;2;3\n", "delimiter": ";"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {"headers": ["Date", "Ticket", "Net"], "data_rows": 1}


def test_a_tracker_csv_with_a_sportsbook_column(
    client: TestClient, headers: dict[str, str]
) -> None:
    out = import_file(client, headers, "tracker_export_b_2026.csv", TRACKER_EXPORT_B)
    assert out["sportsbooks"] == [B] and out["sportsbook"] is None and out["rows"] == 6
    # No tracker bet at Book B yet: the response flags it.
    assert out["unmatched_sportsbooks"] == [B]


def test_unmatched_sportsbooks_compare_folded_names(client: TestClient) -> None:
    headers, user_id = account(client, "fold@example.test")
    seed_bets(client, user_id, [simple_bet("fixture BOOK a", "1.00", "2026-01-02T18:00:00Z")])
    out = import_file(client, headers, "statement_a_2026_per_day_net.csv", STATEMENT_PER_DAY)
    assert out["unmatched_sportsbooks"] == []
    overview = client.get("/v1/records?tz=UTC", headers=headers).json()
    assert overview["tracker_sportsbooks"] == ["fixture BOOK a"]
    assert overview["statements"][0]["unmatched_sportsbooks"] == []


# ------------------------------------------------------------ account limits
def test_statement_limit_per_account(client: TestClient, headers: dict[str, str]) -> None:
    for n in range(limits.MAX_STATEMENTS):
        day = f"2026-{n // 28 + 1:02d}-{n % 28 + 1:02d}"
        response = _post(client, headers, "Date,Net\n", period_start=day, period_end=day)
        assert response.status_code == 201, (n, response.text)
    response = _post(
        client, headers, "Date,Net\n", period_start="2026-06-01", period_end="2026-06-01"
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "statement_limit_reached"


def test_row_limit_per_account(client: TestClient, headers: dict[str, str]) -> None:
    rows = "Date,Net\n" + "2026-01-02,1\n" * limits.MAX_ROWS_PER_STATEMENT
    for month in range(1, 6):
        response = _post(
            client,
            headers,
            rows.replace("2026-01-02", f"2026-{month:02d}-02"),
            period_start=f"2026-{month:02d}-01",
            period_end=f"2026-{month:02d}-28",
        )
        assert response.status_code == 201, response.text
    response = _post(
        client,
        headers,
        "Date,Net\n2026-06-02,1\n",
        period_start="2026-06-01",
        period_end="2026-06-28",
    )
    assert response.status_code == 409


def test_the_line_limit_counts_only_the_accounts_own_lines(
    client: TestClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another account's statement lines never count toward this account's limit, nor
    toward its overview."""
    monkeypatch.setattr(limits, "MAX_ROWS", 3)
    other, _ = account(client, "other@example.test")
    three = "Date,Net\n" + "2026-01-02,1\n" * 3
    assert _post(client, other, three).status_code == 201
    assert _post(client, headers, three).status_code == 201
    over = _post(
        client,
        headers,
        "Date,Net\n2026-02-02,1\n",
        period_start="2026-02-01",
        period_end="2026-02-28",
    )
    assert over.status_code == 409
    for who in (headers, other):
        overview = client.get("/v1/records", params={"tz": "UTC"}, headers=who).json()
        assert overview["used"] == {"statements": 1, "rows": 3}


def test_sportsbook_limit_per_account(client: TestClient, headers: dict[str, str]) -> None:
    def books(first: int, count: int, month: int) -> Any:
        rows = "".join(f"2026-{month:02d}-02,Book {first + n},1\n" for n in range(count))
        return _post(
            client,
            headers,
            "Date,Book,Net\n" + rows,
            sportsbook=None,
            period_start=f"2026-{month:02d}-01",
            period_end=f"2026-{month:02d}-28",
            columns={"date": "Date", "profit": "Net", "sportsbook": "Book"},
        )

    assert books(0, 25, 1).status_code == 201
    assert books(25, 25, 2).status_code == 201
    over = books(50, 1, 3)
    assert over.status_code == 409 and over.json()["error"]["code"] == "statement_limit_reached"
    assert books(0, 25, 3).status_code == 201  # the same 50 again


def test_overlap_rule_is_per_sportsbook(client: TestClient, headers: dict[str, str]) -> None:
    assert _post(client, headers, "Date,Net\n").status_code == 201
    other_book = _post(client, headers, "Date,Net\n", sportsbook=B)
    assert other_book.status_code == 201
    same_spelled_differently = _post(
        client, headers, "Date,Net\n", sportsbook="fixture book a", period_start="2026-01-31"
    )
    assert same_spelled_differently.status_code == 409
    details = same_spelled_differently.json()["error"]["details"]
    assert details["sportsbook"] == A
    next_month = _post(
        client, headers, "Date,Net\n", period_start="2026-02-01", period_end="2026-02-28"
    )
    assert next_month.status_code == 201
