"""F07: what one explanation can cost. ``POST /v1/explain`` takes at most
``max_explain_body_bytes`` (128 KiB) and ``POST /v1/bets/explain`` a limit that follows
``max_bets_per_user`` (``explain/limits.py``), while every other route keeps
``max_body_bytes`` (64 KiB); a live-scale line-history chart (12 books, 3 outcomes, 48
points) fits, and so does the profit chart of an account at the bet limit; the routes take
P0.2's build slots; and the memory one explanation uses is measured with tracemalloc."""

from __future__ import annotations

import gc
import json
import tracemalloc
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from oddvex_api.explain import limits as explain_limits
from oddvex_api.provenance import registry
from oddvex_api.provenance import tag as provenance_tag

from .conftest import AppFactory, auth_headers
from .explain_support import explain_on, insert_long_timeline_account, insert_worst_case_account

NOW = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
BOOKS = [
    "northline",
    "cardinal",
    "summit",
    "blueharbor",
    "kestrel",
    "oldmill",
    "ironwood",
    "redfern",
    "lakeshore",
    "granite",
    "copperline",
    "tidewater",
]


def _chart() -> dict[str, Any]:
    """A live-scale line history: 12 books x 3 outcomes x 48 points (a two-day chart at
    one point an hour), as P0.2 records it."""
    start = datetime(2026, 3, 12, 19, 30, tzinfo=UTC)
    series = []
    for b, book in enumerate(BOOKS):
        for o, outcome in enumerate(("home", "away", "draw")):
            points = [
                [
                    (start + timedelta(hours=h)).isoformat().replace("+00:00", "Z"),
                    None,
                    -110 - ((b + o + h) % 30),
                ]
                for h in range(48)
            ]
            series.append([book, outcome, points])
    calls = [{"method": "history.points", "version": 1, "inputs": ["series"]}]
    fields = {
        "series[*].sportsbook.key": {"call": 0, "output": "book_keys"},
        "series[*].outcome_key": {"call": 0, "output": "outcome_keys"},
        "series[*].points[*].timestamp": {"call": 0, "output": "timestamps"},
        "series[*].points[*].line": {"call": 0, "output": "lines"},
        "series[*].points[*].price": {"call": 0, "output": "prices"},
    }
    return {
        "as_of": "2026-03-14T19:30:00Z",
        "inputs": {"series": series},
        "calls": calls,
        "fields": fields,
    }


def _prices(provenance: dict[str, Any], index: int) -> Any:
    return registry.run("history.points", 1, series=provenance["inputs"]["series"])["prices"][index]


def test_a_live_scale_chart_fits_the_body_limit_and_explains(make_app: AppFactory) -> None:
    app = make_app()
    with TestClient(app) as client:
        explain_on(client)
        settings = app.state.settings
        mode = app.state.provider.data_mode
        provenance = _chart()
        provenance["carrier"] = "LineHistoryOut"
        provenance["tag"] = provenance_tag.sign(
            provenance_tag.key_from(settings.jwt_secret), mode, "LineHistoryOut", provenance
        )
        body = {
            "provenance": provenance,
            "path": "series[7].points[*].price",
            "shown": _prices(provenance, 7),
        }
        size = len(json.dumps(body, separators=(",", ":")))
        assert 64 * 1024 < size < 96 * 1024, size
        answer = client.post("/v1/explain", json=body)
        assert answer.status_code == 200, answer.text[:400]
        assert answer.json()["method"] == "history.points"


def test_each_explain_route_has_its_own_limit_and_every_other_route_keeps_64_kib(
    client: TestClient,
) -> None:
    explain_on(client)
    over = b"{" + b" " * (128 * 1024 - 1) + b"}"
    assert len(over) == 128 * 1024 + 1
    refused = client.post("/v1/explain", content=over, headers={"Content-Type": "application/json"})
    assert refused.status_code == 413
    assert refused.json()["error"]["details"] == {"max_body_bytes": 128 * 1024}
    under = b"{" + b" " * (128 * 1024 - 2) + b"}"
    # Within the limit the body is read (and refused as a validation error, not a 413).
    assert (
        client.post(
            "/v1/explain", content=under, headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    headers = auth_headers(client)
    # POST /v1/bets/explain: a series of 5,000 numbers of the longest text, plus 2 KiB.
    bets_limit = 5000 * 26 + 2048
    assert explain_limits.body_limits(client.app.state.settings) == {  # type: ignore[attr-defined]
        "/v1/explain": 128 * 1024,
        "/v1/bets/explain": bets_limit,
    }
    over = b"{" + b" " * (bets_limit - 1) + b"}"
    refused = client.post(
        "/v1/bets/explain", content=over, headers={**headers, "Content-Type": "application/json"}
    )
    assert refused.status_code == 413
    assert refused.json()["error"]["details"] == {"max_body_bytes": bets_limit}
    under = b"{" + b" " * (bets_limit - 2) + b"}"
    assert (
        client.post(
            "/v1/bets/explain",
            content=under,
            headers={**headers, "Content-Type": "application/json"},
        ).status_code
        == 422
    )
    for path in ("/v1/quant/no-vig", "/v1/bets", "/v1/explain/why"):
        other = client.post(
            path,
            content=b"{" + b" " * (64 * 1024) + b"}",
            headers={**headers, "Content-Type": "application/json"},
        )
        assert other.status_code == 413, path
        assert other.json()["error"]["details"] == {"max_body_bytes": 64 * 1024}


def test_the_bets_route_limit_follows_the_bet_limit(make_app: AppFactory) -> None:
    """Raising ``max_bets_per_user`` raises the limit with it; a small bet limit never
    takes the route below the global 64 KiB (a bet's 20 legs fit in that)."""
    for bets, expected in ((10_000, 10_000 * 26 + 2048), (10, 64 * 1024)):
        app = make_app(max_bets_per_user=bets)
        with TestClient(app) as client:
            explain_on(client)
            over = b"{" + b" " * (expected - 1) + b"}"
            refused = client.post(
                "/v1/bets/explain",
                content=over,
                headers={
                    **auth_headers(client, f"limit{bets}@example.test"),
                    "Content-Type": "application/json",
                },
            )
            assert refused.status_code == 413, bets
            assert refused.json()["error"]["details"] == {"max_body_bytes": expected}


def test_a_series_of_the_longest_numbers_is_read_by_the_bets_route(client: TestClient) -> None:
    """The worst body a client can send ``POST /v1/bets/explain``: ``max_bets_per_user``
    numbers each written with 17 significant digits, a sign and an exponent, with spaced
    separators, and a path of the longest allowed length. It is read and checked (422 for
    this path), never refused with 413."""
    explain_on(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    longest = "-1.2345678901234567e-308"
    shown = "[" + ", ".join([longest] * settings.max_bets_per_user) + "]"
    path = "timeline[*].cumulative_profit" + ".a" * 135
    assert len(path) == 299
    body = (
        '{"source": "summary", "bet_id": null, "path": "'
        + path
        + '", "shown": '
        + shown
        + ', "include_record": false}'
    )
    assert len(body) > 64 * 1024 * 1.9
    answer = client.post(
        "/v1/bets/explain",
        content=body,
        headers={**auth_headers(client), "content-type": "application/json"},
    )
    assert answer.status_code == 422, answer.text[:300]
    assert answer.json()["error"]["code"] == "unknown_path"


def test_the_profit_chart_of_an_account_at_the_bet_limit_explains(client: TestClient) -> None:
    """Regression (review round 2): the tracker's "Explain this line" control posts the
    whole plotted profit series as ``shown``, compact as ``JSON.stringify`` writes it. An
    account at ``max_bets_per_user`` with one settlement day per bet and cumulative profits
    past $5 billion with cents sends more than 64 KiB; the route explains it (200, not
    413), and the memory of that request stays under the per-slot bound."""
    headers = auth_headers(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    insert_long_timeline_account(client, headers)
    explain_on(client)
    timeline = client.get("/v1/bets/summary", headers=headers).json()["timeline"]
    assert len(timeline) == settings.max_bets_per_user
    shown = [point["cumulative_profit"] for point in timeline]
    body = json.dumps(
        {"source": "summary", "path": "timeline[*].cumulative_profit", "shown": shown},
        separators=(",", ":"),
    )
    assert len(body) > 64 * 1024, len(body)
    answers: list[Any] = []

    def explain() -> None:
        answers.append(
            client.post(
                "/v1/bets/explain",
                content=body,
                headers={**headers, "content-type": "application/json"},
            )
        )

    peak = _peak(explain)
    assert answers[0].status_code == 200, answers[0].text[:300]
    assert answers[0].json()["value"] == shown
    print(f"profit chart at {len(shown)} points: body {len(body)} B, route peak {peak} B")
    assert peak < MEMORY_BOUND, peak


def test_a_full_build_slot_answers_429(make_app: AppFactory) -> None:
    app = make_app(provenance_builds_at_once=1, provenance_build_wait_seconds=0)
    with TestClient(app) as client:
        explain_on(client)
        issued = client.post(
            "/v1/quant/no-vig", params={"provenance": "true"}, json={"odds": [-110, -105]}
        ).json()
        body = {"provenance": issued["provenance"], "path": "hold", "shown": issued["hold"]}
        assert client.post("/v1/explain", json=body).status_code == 200
        app.state.provenance_slots.acquire_nowait()
        busy = client.post("/v1/explain", json=body)
        assert busy.status_code == 429 and busy.json()["error"]["code"] == "provenance_busy"
        bets = client.post(
            "/v1/bets/explain",
            json={"source": "summary", "path": "totals.staked", "shown": 0},
            headers=auth_headers(client),
        )
        assert bets.status_code == 429
        # The catalog of static rules needs no slot.
        assert client.get("/v1/explain/why").status_code == 200
        app.state.provenance_slots.release()
        assert client.post("/v1/explain", json=body).status_code == 200


def _peak(run: Any) -> int:
    gc.collect()
    tracemalloc.start()
    try:
        run()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


#: The bound on one explanation's Python allocations that the slot arithmetic relies on:
#: four build slots x 24 MB in the 768 MB API container (design note, section 9).
MEMORY_BOUND = 24 * 1024 * 1024


def test_memory_of_a_whole_account_explanation_through_the_route(client: TestClient) -> None:
    """What ``POST /v1/bets/explain`` itself allocates for an account at
    ``max_bets_per_user`` worst-case bets (P0.2's widest text): loading the facts, the
    summary or analytics build under a collector, ``seal()`` (its encodings included), the
    body dump and the explanation, measured with tracemalloc around the request. Each
    peak is under the 24 MB per slot the design relies on."""
    headers = auth_headers(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    insert_worst_case_account(client, headers)
    explain_on(client)
    staked = client.get("/v1/bets/summary", headers=headers).json()["totals"]["staked"]
    peaks: dict[str, int] = {}
    for source, path, shown in (
        ("summary", "totals.staked", staked),
        ("analytics", "settled_count", settings.max_bets_per_user),
    ):
        answers: list[Any] = []

        def explain(
            source: str = source, path: str = path, shown: Any = shown, into: list[Any] = answers
        ) -> None:
            into.append(
                client.post(
                    "/v1/bets/explain",
                    json={"source": source, "path": path, "shown": shown},
                    headers=headers,
                )
            )

        peaks[source] = _peak(explain)
        assert answers[0].status_code == 200, answers[0].text[:300]
        assert len(answers[0].json()["inputs"][0]["rows"]) == 100
    print(f"route peaks at {settings.max_bets_per_user} bets: {peaks}")
    assert all(peak < MEMORY_BOUND for peak in peaks.values()), peaks


def test_memory_of_a_live_scale_chart_explanation_through_the_route(
    client: TestClient,
) -> None:
    """``POST /v1/explain`` with the live-scale chart body (12 books x 3 outcomes x 48
    points, between 64 and 96 KiB): reading and validating the body, the tag check, the
    re-run and the answer, measured with tracemalloc around the request: under 6 MB."""
    explain_on(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    mode = client.app.state.provider.data_mode  # type: ignore[attr-defined]
    provenance = _chart()
    provenance["carrier"] = "LineHistoryOut"
    provenance["tag"] = provenance_tag.sign(
        provenance_tag.key_from(settings.jwt_secret), mode, "LineHistoryOut", provenance
    )
    text = json.dumps(
        {
            "provenance": provenance,
            "path": "series[7].points[*].price",
            "shown": _prices(provenance, 7),
        },
        separators=(",", ":"),
    )
    answers: list[Any] = []

    def explain() -> None:
        answers.append(
            client.post("/v1/explain", content=text, headers={"content-type": "application/json"})
        )

    peak = _peak(explain)
    assert answers[0].status_code == 200, answers[0].text[:300]
    print(f"route peak, live-scale chart: {peak} bytes")
    assert peak < 6 * 1024 * 1024


def test_the_longest_bet_stays_under_p0_2s_bound_when_tagged() -> None:
    """With ``tap_to_explain`` on, each tagged provenance carries its ``carrier`` and
    ``tag`` (charged to P0.2's budget). The longest possible bet provenance still fits
    P0.2's 4,000 B bound for the streamed bet list."""
    from oddvex_api.bets.service import bet_out
    from oddvex_api.provenance.collector import Collector

    from .test_provenance_limits import _longest_bet

    key = provenance_tag.key_from("test-secret")
    plain = bet_out(_longest_bet(), Collector(NOW))
    tagged = bet_out(
        _longest_bet(),
        Collector(NOW, tag_key=key, tag_max=120 * 1024, data_mode="synthetic"),
    )
    assert plain.provenance is not None and tagged.provenance is not None
    assert tagged.provenance.tag is not None
    sizes = [len(p.model_dump_json()) for p in (plain.provenance, tagged.provenance)]
    print(f"longest bet provenance: {sizes[0]} B untagged, {sizes[1]} B tagged")
    assert sizes[1] < 4000
