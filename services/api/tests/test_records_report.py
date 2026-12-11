"""F05: the tax-year report beyond the "Done when" lines: provenance with and without the
estimate, the bounds (sportsbooks, build slots, PDF pages, sizes) and the year rules."""

from __future__ import annotations

import ast
import itertools
import json
import tracemalloc
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.provenance import collector, registry
from oddvex_api.provenance.bindings import bound_paths
from oddvex_api.provenance.replay import extract, plain, reproduce, same
from oddvex_api.quant import records as quant_records
from oddvex_api.records import export, limits, pdf, service
from oddvex_api.records.schemas import TaxEstimateOut, TaxYearReportOut

from .conftest import AppFactory
from .records_support import (
    MID_2026,
    NEW_YEAR_2027,
    STATEMENT_MAY_DEC,
    STATEMENT_Q1,
    A,
    account,
    enable,
    import_file,
    records_client,
    report,
    seed_bets,
    seed_tracker,
    simple_bet,
)


@pytest.fixture
def client(make_app: AppFactory):  # type: ignore[no-untyped-def]
    with records_client(make_app, NEW_YEAR_2027) as test_client:
        enable(test_client, "calculation_provenance")
        yield test_client


def _seeded(client: TestClient) -> dict[str, str]:
    headers, user_id = account(client)
    seed_tracker(client, user_id)
    import_file(client, headers, "statement_a_2026_q1.csv", STATEMENT_Q1)
    import_file(client, headers, "statement_a_2026_may_dec.csv", STATEMENT_MAY_DEC)
    return headers


def _replays(carrier: dict[str, Any]) -> int:
    prov = json.loads(json.dumps(carrier["provenance"]))
    body = {k: v for k, v in carrier.items() if k != "provenance"}
    expected = reproduce(prov)
    for path, value in expected.items():
        assert same(value, extract(plain(body), path)), path
    return len(expected)


# ---------------------------------------------------------------- provenance
@pytest.mark.parametrize("estimate_on", [True, False])
def test_provenance_answers_and_replays(client: TestClient, estimate_on: bool) -> None:
    enable(client, "tax_estimate", on=estimate_on)
    headers = _seeded(client)
    body = report(client, headers, provenance="true")
    assert body["provenance"]["as_of"] == "2027-01-02T12:00:00Z"
    assert [c["method"] for c in body["provenance"]["calls"]] == ["records.tax_year"]
    assert _replays(body) == len(bound_paths(TaxYearReportOut)) > 30
    if estimate_on:
        estimate = body["estimate"]
        assert [c["method"] for c in estimate["provenance"]["calls"]] == ["records.loss_estimate"]
        assert _replays(estimate) == len(bound_paths(TaxEstimateOut)) == 8
    else:
        assert body["estimate"] is None
    plain_body = report(client, headers)
    assert "provenance" not in plain_body
    stripped = {k: v for k, v in body.items() if k != "provenance"}
    if estimate_on:
        stripped["estimate"] = {k: v for k, v in body["estimate"].items() if k != "provenance"}
    assert stripped == plain_body


def test_provenance_is_refused_whole_above_its_budget(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = _seeded(client)
    monkeypatch.setitem(collector._LIMITS, "get_tax_year_report", 1_000)
    response = client.get(
        "/v1/records/tax-years/2026", params={"tz": "UTC", "provenance": "true"}, headers=headers
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "provenance_too_large"
    assert report(client, headers, tz="UTC")["totals"]["wagers"] == 58


def test_provenance_budget_arithmetic() -> None:
    """With ordinary sportsbook names an account at both limits fits the 6 MiB budget; the
    longest names in the widest characters do not, and get the 422 above."""
    assert collector.limit_for("get_tax_year_report") == limits.REPORT_PROVENANCE_BYTES
    when = '"2026-12-31T23:59:59.999999Z"'
    ordinary = len(f'["fanduel","FanDuel","-1234.56",{when},"settled"],')
    widest = len(f'["{"x" * 255 * 6}","{"x" * 80 * 6}","-999999999999.99",{when},"settled"],')
    row = len('[24,"2026-12-31","-999999999999.99","999999999999.99","999999999999.99"],')
    # Wagers appear twice with the estimate (one carrier each); rows once.
    realistic = 2 * 5_000 * ordinary + 10_000 * row
    assert realistic < limits.REPORT_PROVENANCE_BYTES // 2
    assert 2 * 5_000 * widest > limits.REPORT_PROVENANCE_BYTES


# -------------------------------------------------------------------- bounds
def test_too_many_sportsbooks_is_refused(client: TestClient) -> None:
    headers, user_id = account(client)
    bets = [
        simple_bet(f"Book {n}", "1.00", "2026-03-01T18:00:00Z")
        for n in range(limits.MAX_REPORT_SPORTSBOOKS + 1)
    ]
    seed_bets(client, user_id, bets)
    response = client.get("/v1/records/tax-years/2026", params={"tz": "UTC"}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "too_many_sportsbooks"
    fewer, fewer_id = account(client, "fewer@example.test")
    seed_bets(client, fewer_id, bets[:-1])
    assert len(report(client, fewer, tz="UTC")["by_sportsbook"]) == limits.MAX_REPORT_SPORTSBOOKS


def test_build_slots_are_global_and_per_user(client: TestClient) -> None:
    headers, _ = account(client)
    other, _ = account(client, "second@example.test")
    path = "/v1/records/tax-years/2026"
    counter = service._counter(type("R", (), {"app": client.app})())  # type: ignore[arg-type]
    for _ in range(limits.BUILDS_AT_ONCE):
        assert counter.enter("all", limits.BUILDS_AT_ONCE)
    busy = client.get(path, params={"tz": "UTC"}, headers=headers)
    assert busy.status_code == 429 and busy.headers["Retry-After"] == "1"
    assert busy.json()["error"]["code"] == "records_busy"
    for _ in range(limits.BUILDS_AT_ONCE):
        counter.leave("all")
    user_id = client.get("/v1/me", headers=headers).json()["id"]
    assert counter.enter(f"user:{user_id}", 1)
    assert client.get(path, params={"tz": "UTC"}, headers=headers).status_code == 429
    assert client.get(path, params={"tz": "UTC"}, headers=other).status_code == 200
    counter.leave(f"user:{user_id}")
    assert client.get(path, params={"tz": "UTC"}, headers=headers).status_code == 200
    assert counter.active("all") == 0


def test_reports_have_a_per_user_ceiling(make_app: AppFactory) -> None:
    """One user cannot hold their build slot with back-to-back reports: at most
    ``REPORTS_PER_MINUTE`` a minute, then 429 ``rate_limited``; other users and the export
    (its own ``export`` bucket) are not affected."""
    with records_client(make_app, NEW_YEAR_2027, rate_limit_enabled=True) as client:
        headers, _ = account(client)
        other, _ = account(client, "second@example.test")
        path = "/v1/records/tax-years/2026"
        for _ in range(limits.REPORTS_PER_MINUTE):
            assert client.get(path, params={"tz": "UTC"}, headers=headers).status_code == 200
        refused = client.get(path, params={"tz": "UTC"}, headers=headers)
        assert refused.status_code == 429 and int(refused.headers["Retry-After"]) >= 1
        assert refused.json()["error"]["code"] == "rate_limited"
        assert client.get(path, params={"tz": "UTC"}, headers=other).status_code == 200
        export_ok = client.get(
            f"{path}/export", params={"tz": "UTC", "format": "csv_days"}, headers=headers
        )
        assert export_ok.status_code == 200
        assert service._counter(type("R", (), {"app": client.app})()).active("all") == 0  # type: ignore[arg-type]


def test_report_builders_keep_no_running_tally() -> None:
    """P0.2's check refuses ``sum(`` and ``round(`` in the records builders; a hand-written
    ``total += ...`` loop would get past it. The builders that fill the report and the
    export hold no augmented assignment at all (counts come from the methods or from
    the database: ``statements.stored_rows``)."""
    root = Path(service.__file__).parent
    for name in ("service.py", "export.py"):
        tree = ast.parse((root / name).read_text())
        found = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.AugAssign)]
        assert found == [], name


def test_tax_year_range_and_the_current_year_follow_the_time_zone(make_app: AppFactory) -> None:
    # 03:00 UTC on 1 January 2027 is still 2026 in New York.
    moment = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)
    with records_client(make_app, moment) as client:
        headers, user_id = account(client)
        seed_bets(client, user_id, [simple_bet(A, "1.00", "2024-06-01T18:00:00Z")])
        ny = client.get("/v1/records?tz=America/New_York", headers=headers).json()
        utc = client.get("/v1/records?tz=UTC", headers=headers).json()
        assert (ny["current_tax_year"], ny["tax_years"]) == (2026, [2026, 2025, 2024])
        assert (utc["current_tax_year"], utc["tax_years"]) == (2027, [2027, 2026, 2025, 2024])
        late = client.get("/v1/records/tax-years/2027?tz=America/New_York", headers=headers)
        assert late.status_code == 422
        assert late.json()["error"]["details"] == {"earliest": 2000, "latest": 2026}
        assert client.get("/v1/records/tax-years/1999?tz=UTC", headers=headers).status_code == 422
        assert client.get("/v1/records/tax-years/2027?tz=UTC", headers=headers).status_code == 200
        bad_zone = client.get("/v1/records/tax-years/2026?tz=Europe/Paris", headers=headers)
        assert bad_zone.status_code == 422


def test_a_report_without_a_statement_is_all_missing(make_app: AppFactory) -> None:
    with records_client(make_app, MID_2026) as client:
        headers, user_id = account(client)
        seed_bets(client, user_id, [simple_bet(A, "-3.00", "2026-02-01T18:00:00Z")])
        body = report(client, headers)
        assert body["by_sportsbook"][0]["status"] == "no_statement"
        assert body["missing_periods"] == [
            {"sportsbook": A, "start": "2026-01-01", "end": "2026-06-15", "days": 166, "wagers": 1}
        ]
        assert body["note"].startswith("Winnings and losses come from your settled bets")


def test_bets_without_an_amount_are_counted_apart(client: TestClient) -> None:
    headers, user_id = account(client)
    bet = simple_bet(A, "1.00", "2026-04-01T18:00:00Z")
    seed_bets(client, user_id, [bet, {**bet, "profit": None, "payout": None}])
    totals = report(client, headers)["totals"]
    assert (totals["wagers"], totals["wagers_without_amount"]) == (1, 1)


# --------------------------------------------------- the largest allowed report
#: The most missing periods the stored limits allow: every statement covering a sportsbook
#: can split one uncovered run of it into two, so at most one run per sportsbook (60) plus
#: one per statement and sportsbook it names (60 statements x 25).
MOST_MISSING_PERIODS = limits.MAX_REPORT_SPORTSBOOKS + (
    limits.MAX_STATEMENTS * limits.MAX_BOOKS_PER_STATEMENT
)


def _largest_inputs(
    name_char: str,
) -> tuple[list[list[Any]], list[list[Any]], list[dict[str, Any]]]:
    """The largest report the stored limits allow, with the most missing periods.

    60 sportsbooks (the report limit): 50 with statements (the account limit) and 10 with
    bets only. 60 statements (the account limit) of 25 sportsbooks each (the file limit),
    in two groups of 25 sportsbooks: each group has 30 statements of 11 days with one day
    between them, starting on 2 January, so each statement splits its sportsbooks'
    uncovered runs: 50 x 31 + 10 = 1,560 missing periods, the bound. 10,000 statement lines
    (the account limit; at most 167 a file) and 5,000 bets (``max_bets_per_user``'s
    default) on 15,000 distinct sportsbook days. Names and labels of 80 characters."""
    names = [(name_char * 78 + f"{n:02d}") for n in range(limits.MAX_REPORT_SPORTSBOOKS)]
    keys = [f"key {n:02d}" for n in range(limits.MAX_REPORT_SPORTSBOOKS)]
    first = date(2026, 1, 1)
    statements, shown, used = [], [], set()
    for index in range(limits.MAX_STATEMENTS):
        group, k = index % 2, index // 2
        books = list(range(25 * group, 25 * group + limits.MAX_BOOKS_PER_STATEMENT))
        lo, hi = 1 + 12 * k, 11 + 12 * k
        lines = 167 if index < 40 else 166  # 40 x 167 + 20 x 166 = 10,000
        slots = [(b, d) for d in range(lo, hi + 1) for b in books][:lines]
        used.update(slots)
        statements.append(
            [
                f"st_{index}",
                (first + timedelta(days=lo)).isoformat(),
                (first + timedelta(days=hi)).isoformat(),
                [[names[b], keys[b]] for b in books],
                # [book index, date, profit, stake, payout]
                [
                    [
                        b - books[0],
                        (first + timedelta(days=d)).isoformat(),
                        "999999999.99",
                        None,
                        None,
                    ]
                    for b, d in slots
                ],
            ]
        )
        shown.append(
            {
                "statement_id": f"st_{index}",
                "label": name_char * limits.LABEL_CHARACTERS,
                "kind": ("sportsbook_statement", "tracker_csv")[group],
                "period_start": first + timedelta(days=lo),
                "period_end": first + timedelta(days=hi),
            }
        )
    assert len(used) == limits.MAX_ROWS
    # The import rules hold: one statement at a time per sportsbook on any date.
    for book in range(50):
        spans = sorted((st[1], st[2]) for st in statements if [names[book], keys[book]] in st[3])
        assert len(spans) == 30 and all(a[1] < b[0] for a, b in itertools.pairwise(spans))
    free = [(b, d) for b in range(50, 60) for d in range(365)]
    free += [(b, d) for b in range(50) for d in range(365) if (b, d) not in used]
    wagers = []
    for b, d in free[:5_000]:
        when = datetime(2026, 1, 1, 18, tzinfo=UTC) + timedelta(days=d)
        wagers.append([keys[b], names[b], "-999999999.99", when.isoformat(), "settled"])
    return wagers, statements, shown


def _largest_model(name_char: str) -> tuple[TaxYearReportOut, int]:
    wagers, statements, shown = _largest_inputs(name_char)
    period = {"tax_year": 2026, "time_zone": "America/New_York"}
    tracemalloc.start()
    out = registry.run(
        "records.tax_year",
        wagers=wagers,
        statements=statements,
        period=period,
        clock={"now": "2027-01-02T12:00:00Z"},
    )
    columns = (
        ("days", service._DAY_FIELDS),
        ("by_sportsbook", service._BOOK_FIELDS),
        ("missing_periods", service._MISSING_FIELDS),
    )
    rows = {
        prefix: [
            dict(zip(fields, values, strict=True))
            for values in zip(*(out[f"{prefix}[*].{f}"] for f in fields), strict=True)
        ]
        for prefix, fields in columns
    }
    model = TaxYearReportOut(
        tax_year=2026,
        time_zone="America/New_York",
        as_of=datetime(2027, 1, 2, 12, tzinfo=UTC),
        through=date(2026, 12, 31),
        totals={k: out[f"totals.{k}"] for k in service._TOTALS},
        by_sportsbook=rows["by_sportsbook"],
        days=rows["days"],
        missing_periods=rows["missing_periods"],
        statements=shown,
        note=service.NOTE.format(zone="America/New_York"),
    )
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return model, peak


def test_the_largest_allowed_report_and_packet_stay_within_their_bounds() -> None:
    # Two-byte names: the largest JSON and CSV of the printable names (f05.md has the
    # figures for ASCII and control-character names too).
    model, peak_method = _largest_model("é")
    assert len(model.days) == 15_000
    assert len(model.by_sportsbook) == limits.MAX_REPORT_SPORTSBOOKS
    assert len(model.missing_periods) == MOST_MISSING_PERIODS == 1_560
    assert len(model.statements) == limits.MAX_STATEMENTS
    # Measured: 6.5 MB of JSON and a 3.8 MB days CSV (5.0 MB as the export answer's base64).
    assert len(model.model_dump_json().encode()) < 7_500_000
    pages = pdf.page_count(export.packet_lines(model))
    # Measured 2026-12-03: 310 pages with these names, 304 with ASCII ones (f05.md).
    assert pages < limits.MAX_PDF_PAGES
    assert len(export.packet_pdf(model)) < 3_000_000
    assert peak_method < 80_000_000
    assert len(export.days_csv(model)) < 4_500_000


def test_packet_too_large_is_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(pdf.PacketTooLarge):
        pdf.render([pdf.text_line("x")] * (pdf.LINES_PER_PAGE * 3 + 1), title="t", max_pages=3)
    assert pdf.page_count([pdf.text_line("x")] * pdf.LINES_PER_PAGE) == 1
    headers = _seeded(client)
    monkeypatch.setattr(limits, "MAX_PDF_PAGES", 1)
    response = client.get(
        "/v1/records/tax-years/2026/export",
        params={"tz": "UTC", "format": "pdf"},
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "packet_too_large"
    ok = client.get(
        "/v1/records/tax-years/2026/export",
        params={"tz": "UTC", "format": "csv_days"},
        headers=headers,
    )
    assert ok.status_code == 200


def test_quant_refuses_more_than_cents() -> None:
    with pytest.raises(ValueError):
        quant_records.cents("1.005")
    assert quant_records.money_text(quant_records.cents("-0.00")) == "0.00"


# ------------------------------------------------------------- one user's data
def test_a_report_and_the_overview_hold_only_the_accounts_own_data(client: TestClient) -> None:
    """Another account's bets, statements and statement lines never reach this account's
    report, export or overview."""
    headers = _seeded(client)
    other, other_id = account(client, "other@example.test")
    seed_bets(client, other_id, [simple_bet("Other Book", "7.00", "2026-02-01T18:00:00Z")])
    response = client.post(
        "/v1/records/statements",
        json={
            "label": "Other account's file",
            "kind": "sportsbook_statement",
            "sportsbook": A,
            "period_start": "2026-04-01",
            "period_end": "2026-04-30",
            "date_format": "iso",
            "columns": {"date": "Date", "profit": "Net"},
            "csv": "Date,Net\n2026-04-02,1.00\n2026-04-03,2.00\n",
        },
        headers=other,
    )
    assert response.status_code == 201, response.text
    mine = report(client, headers)
    assert [st["label"] for st in mine["statements"]] == [
        STATEMENT_Q1["label"],
        STATEMENT_MAY_DEC["label"],
    ]
    assert "Other Book" not in {book["sportsbook"] for book in mine["by_sportsbook"]}
    # April stays a missing period of Fixture Book A here: the other account's April
    # statement covers nothing of this account's.
    assert {"start": "2026-04-01", "end": "2026-04-30"}.items() <= next(
        p for p in mine["missing_periods"] if p["sportsbook"] == A
    ).items()
    overview = client.get("/v1/records", params={"tz": "UTC"}, headers=headers).json()
    assert overview["used"] == {"statements": 2, "rows": 43}
    theirs = report(client, other)
    assert [st["label"] for st in theirs["statements"]] == ["Other account's file"]
    assert theirs["totals"]["wagers"] == 1


def test_the_export_allowance_is_used_only_by_an_export_that_is_built(
    make_app: AppFactory,
) -> None:
    """A request refused for want of a build slot (429 ``records_busy``) or for its year
    (422) does not use up one of the hourly exports it shares with the account export."""
    with records_client(make_app, NEW_YEAR_2027, rate_limit_enabled=True) as client:
        headers, user_id = account(client)
        hourly = int(client.app.state.settings.rate_limit_export_per_hour)  # type: ignore[attr-defined]
        path = "/v1/records/tax-years/2026/export"
        params = {"tz": "UTC", "format": "csv_days"}
        counter = service._counter(type("R", (), {"app": client.app})())  # type: ignore[arg-type]
        assert counter.enter(f"user:{user_id}", 1)
        for _ in range(hourly + 1):
            busy = client.get(path, params=params, headers=headers)
            assert busy.json()["error"]["code"] == "records_busy"
        counter.leave(f"user:{user_id}")
        for _ in range(hourly + 1):
            late = client.get("/v1/records/tax-years/2030/export", params=params, headers=headers)
            assert late.json()["error"]["code"] == "tax_year_out_of_range"
        for _ in range(hourly):
            assert client.get(path, params=params, headers=headers).status_code == 200
        refused = client.get(path, params=params, headers=headers)
        assert refused.status_code == 429 and refused.json()["error"]["code"] == "rate_limited"
        # The account export shares the bucket.
        assert client.get("/v1/me/export", headers=headers).status_code == 429


# ------------------------------------------------------ the methods, at the edges
def _tax_year(wagers: list[list[Any]], statements: list[list[Any]]) -> dict[str, Any]:
    return quant_records.tax_year(
        wagers,
        statements,
        {"tax_year": 2026, "time_zone": "UTC"},
        {"now": "2026-02-28T12:00:00Z"},
    )


def _bet(key: str, profit: str, day: str) -> list[Any]:
    return [key, key.title(), profit, f"{day}T12:00:00+00:00", "settled"]


def test_totals_that_match_with_days_that_differ_are_total_matches() -> None:
    """The statement dates two bets a day apart from the tracker (a statement kept in
    another time zone): each day differs, the covered totals match exactly."""
    out = _tax_year(
        [_bet("a", "10.00", "2026-01-05"), _bet("a", "-5.00", "2026-01-06")],
        [
            [
                "st",
                "2026-01-01",
                "2026-01-31",
                [["A", "a"]],
                [[0, "2026-01-05", "-5.00", None, None], [0, "2026-01-06", "10.00", None, None]],
            ]
        ],
    )
    assert out["days[*].status"] == ["differs", "differs"]
    assert out["by_sportsbook[*].status"] == ["total_matches"]
    assert out["by_sportsbook[*].difference_net"] == ["0.00"]


def test_a_statement_with_no_lines_matches_a_tracker_with_no_bets_in_it() -> None:
    """A statement listing no wagers for a period with no tracked bets in it: every
    covered day agrees (there is none to compare), so the sportsbook matches."""
    out = _tax_year(
        [_bet("a", "3.00", "2026-02-10")],
        [["st", "2026-01-01", "2026-01-31", [["A", "a"]], []]],
    )
    assert out["by_sportsbook[*].covered_days"] == [31]
    assert out["by_sportsbook[*].status"] == ["match"]


def test_a_missing_period_counts_the_bets_on_its_first_and_last_days() -> None:
    out = _tax_year(
        [
            _bet("a", "1.00", "2026-01-01"),
            _bet("a", "1.00", "2026-01-04"),
            _bet("a", "1.00", "2026-01-11"),
            _bet("a", "1.00", "2026-02-28"),
        ],
        [["st", "2026-01-05", "2026-01-10", [["A", "a"]], []]],
    )
    periods = list(
        zip(
            out["missing_periods[*].start"],
            out["missing_periods[*].end"],
            out["missing_periods[*].wagers"],
            strict=True,
        )
    )
    assert periods == [("2026-01-01", "2026-01-04", 2), ("2026-01-11", "2026-02-28", 2)]


def test_the_estimate_names_the_loss_cap_when_it_equals_the_winnings() -> None:
    from oddvex_api.records import tax_rules

    out = quant_records.loss_estimate(
        [_bet("a", "90.00", "2026-03-01"), _bet("a", "-100.00", "2026-03-02")],
        {"tax_year": 2026, "time_zone": "UTC"},
        tax_rules.RULES,
    )
    assert (out["loss_cap"], out["winnings"]) == ("90.00", "90.00")
    assert (out["deductible_estimate"], out["limited_by"]) == ("90.00", "losses")
