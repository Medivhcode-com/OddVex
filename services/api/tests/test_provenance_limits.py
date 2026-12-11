"""P0.2: what one provenance request may store, hold and send, on the shared server.

The per-response cap (4 MiB of provenance, refused with 422 and never truncated), the
streamed bet list's bound, the summary at the bet limit, the per-address rate, the build
slots and the memory of the largest synthetic build.
"""

from __future__ import annotations

import json
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.provenance import collector
from oddvex_api.provenance.collector import Collector, ProvenanceTooLarge

from .conftest import FROZEN_NOW, AppFactory, auth_headers
from .provenance_support import EVENT_UPCOMING, set_flag_on

PROVENANCE = {"provenance": "true"}
ODDS = f"/v1/events/{EVENT_UPCOMING}/odds"

#: A character JSON writes as six bytes (``\u0001``): the most any character the API
#: accepts takes in a body (control characters; a lone surrogate is refused at input).
_WIDEST = "\x01"


def _size(provenance: Any) -> int:
    return len(provenance.__pydantic_serializer__.to_json(provenance))


# ------------------------------------------------------------------ the cap
def test_over_the_cap_the_request_refuses_and_never_truncates(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_flag_on(client)
    assert client.get("/v1/props", params=PROVENANCE).status_code == 200
    monkeypatch.setattr(collector, "MAX_PROVENANCE_BYTES", 20_000)
    refused = client.get("/v1/props", params=PROVENANCE)
    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "provenance_too_large"
    assert error["details"] == {"limit_bytes": 20_000}
    assert "Narrow the request with league or market." in error["message"]
    # Without the parameter the same request is the plain answer.
    assert client.get("/v1/props").status_code == 200


def test_the_boundary_pass_counts_a_nested_carrier_each_time_it_is_embedded(
    client: TestClient,
) -> None:
    """A memoised event summary charged once by its build is counted once per row at the
    route boundary."""
    from oddvex_api.board import Board

    state = client.app.state  # type: ignore[attr-defined]
    prov = Collector(FROZEN_NOW)
    board = Board(state.provider, state.settings, state.cache, prov)
    event = next(e for e in state.provider.list_events() if e.id == EVENT_UPCOMING)
    summary = board.event_summary(event)
    one = _size(summary.provenance)
    assert prov.used == one
    tight = Collector(FROZEN_NOW, limit=one + one // 2)
    tight.check_total([summary])
    with pytest.raises(ProvenanceTooLarge):
        tight.check_total([summary, summary])


def _provenance_bytes(body: Any) -> int:
    """The JSON size of every ``provenance`` member in a response body."""
    if isinstance(body, dict):
        own = body.get("provenance")
        mine = len(json.dumps(own, separators=(",", ":"), ensure_ascii=False)) if own else 0
        return mine + sum(_provenance_bytes(v) for k, v in body.items() if k != "provenance")
    if isinstance(body, list):
        return sum(_provenance_bytes(item) for item in body)
    return 0


def test_a_narrow_value_request_is_charged_only_for_the_rows_it_returns(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``limit`` and ``min_edge`` narrow the value screen's provenance, as its refusal
    says: rows the request does not return are never built with provenance, so they are
    not charged against the budget."""
    set_flag_on(client)
    full = client.get("/v1/value", params=PROVENANCE).json()
    one = client.get("/v1/value", params={**PROVENANCE, "limit": 1}).json()
    assert len(full["rows"]) >= 2 and len(one["rows"]) == 1
    assert one["rows"][0] == full["rows"][0]
    whole, narrow = _provenance_bytes(full), _provenance_bytes(one)
    monkeypatch.setattr(collector, "MAX_PROVENANCE_BYTES", (whole + narrow) // 2)
    assert client.get("/v1/value", params={**PROVENANCE, "limit": 1}).status_code == 200
    refused = client.get("/v1/value", params=PROVENANCE)
    assert refused.status_code == 422
    assert refused.json()["error"]["message"].endswith(
        "Narrow the request with league, market, min_edge or limit."
    )


# ------------------------------------------------------- bets and the summary
def _longest_bet() -> Any:
    """A 20-leg bet with every value at its longest that still verifies: both records
    present, so nothing is replaced by a (shorter) marker. Every free-text value is the
    widest text its column holds. The longest bet is 3,552 B, so a later change that adds
    more than about 440 B of text to a bet's provenance (any per-leg text field, or the
    80-character sportsbook) breaks the 4,000 B bound below; a shorter one would not."""
    from oddvex_api.bets.service import settle_record_holds
    from oddvex_api.db import Bet, BetLeg
    from oddvex_api.provenance.records import Recorder

    when = datetime(2026, 3, 14, 19, 29, 59, 999999, tzinfo=UTC)
    prices = ["9000000000.000000", *["1.000001"] * 19]
    legs = [
        BetLeg(
            id=f"{i:032d}",
            position=i,
            selection=_WIDEST * 200,
            market=_WIDEST * 40,
            league=_WIDEST * 32,
            event_id=_WIDEST * 64,
            event_label=_WIDEST * 200,
            line=Decimal("-99999999.99"),
            odds_decimal=Decimal(price),
            closing_odds_decimal=Decimal("9999999999.999999"),
            result="half_lost",
        )
        for i, price in enumerate(prices)
    ]
    recorder = Recorder(when)
    priced, price_record = recorder.run("tracker.parlay_price", "pricing", {"legs": prices})
    stake = "999999999999.99"
    outputs, settle_record = recorder.run(
        "tracker.settle_parlay",
        "settlement",
        {"stake": stake, "legs": [[p, "half_lost"] for p in prices]},
    )
    bet = Bet(
        id="b" * 32,
        user_id="u" * 32,
        bet_type="parlay",
        status="settled",
        result=outputs["result"],
        sport="multi",
        sportsbook=_WIDEST * 80,
        notes=_WIDEST * 2000,
        stake=Decimal(stake),
        odds_decimal=Decimal(priced["odds_decimal"]),
        odds_source="legs",
        payout=Decimal(outputs["payout"]),
        profit=Decimal(outputs["profit"]),
        placed_at=when,
        settled_at=when,
        settled_by="user",
        source="manual",
        created_at=when,
        updated_at=when,
        price_record=price_record,
        settle_record=settle_record,
    )
    bet.legs = legs
    assert settle_record_holds(bet, settle_record)
    return bet


def test_longest_possible_bet_provenance_is_under_4000_bytes() -> None:
    """``list_bets`` streams and cannot refuse halfway, so one bet's provenance is bounded:
    a page of at most 1,000 bets then stays under 4,000,000 B, below the 4 MiB cap."""
    from oddvex_api.bets.service import bet_out

    out = bet_out(_longest_bet(), Collector(FROZEN_NOW))
    assert out.provenance is not None
    fields = out.provenance.fields
    assert not any(f.unrecorded for f in fields.values())
    assert _size(out.provenance) < 4000
    assert collector.MAX_PROVENANCE_BYTES > 1000 * 4000


def test_longest_possible_bet_provenance_with_dollar_view_is_under_4000_bytes() -> None:
    """F06: with Dollar View the bet's provenance gains two calls and three field entries
    (3,552 B becomes 3,868 B), still under the 4,000 B a streamed page is bounded by."""
    from oddvex_api.bets.service import bet_out
    from oddvex_api.dollar_view.view import DollarView

    prov = Collector(FROZEN_NOW)
    prov.options = frozenset({"dollar_view"})
    out = bet_out(_longest_bet(), prov, DollarView(on=True))
    assert out.provenance is not None and out.combined_price_dollars is not None
    assert {"combined_price_dollars", "legs[*].dollars", "legs[*].closing_price_dollars"} <= set(
        out.provenance.fields
    )
    assert _size(out.provenance) < 4000


def test_no_accepted_character_takes_more_json_than_the_widest() -> None:
    from pydantic_core import to_json

    def cost(text: str) -> int:
        return len(to_json(text)) - 2

    assert cost(_WIDEST) == 6
    samples = [chr(code) for code in range(0x20)] + ['"', "\\", "\x7f", "\u2028", "\U0010ffff"]
    assert max(cost(char) for char in samples) == 6


def _worst_fact_line() -> list[object]:
    """The longest ``facts`` line a stored bet can give: every value at its column's
    length, every free-text value (league, sportsbook, market) made of the widest
    character, the CLV the longest a float prints as."""
    from typing import get_args

    from oddvex_api.bets.schemas import BetResult, BetStatus, BetType
    from oddvex_api.db import Bet, BetLeg

    def width(column: Any) -> int:
        return int(column.property.columns[0].type.length)

    def longest(literal: Any) -> str:
        return max(get_args(literal), key=len)

    time = "2026-03-14T19:29:59.999999Z"
    return [
        "f" * width(Bet.id),
        longest(BetStatus),
        longest(BetResult),
        _WIDEST * width(Bet.sport),
        _WIDEST * width(Bet.sportsbook),
        longest(BetType),
        "999999999999.99",  # MONEY, Numeric(14, 2); a stake is above 0
        "-999999999999.99",
        "9999999999.999999",  # ODDS, Numeric(16, 6)
        time,
        time,
        _WIDEST * width(BetLeg.market),
        -1.2345678901234567e-300,
    ]


def test_summary_and_analytics_fit_their_budget_at_the_bet_limit(client: TestClient) -> None:
    """``max_bets_per_user`` worst ``facts`` lines plus the fixed part of the provenance stay
    under the whole-account budget, whatever text the bets hold: 1,133 B a line and about
    2.2 kB fixed, about 5.67 MB at 5,000 bets against 6 MiB. Raising the bet limit past
    about 5,550 makes this fail. The same account would not fit the 4 MiB budget of the
    other answers (past about 3,700 such bets)."""
    from oddvex_api.bets.analytics import analyze
    from oddvex_api.bets.service import summarize

    settings = client.app.state.settings  # type: ignore[attr-defined]
    line = len(json.dumps(_worst_fact_line(), separators=(",", ":"))) + 1
    assert line == 1133
    for build, operation in ((summarize, "get_bet_summary"), (analyze, "get_bet_analytics")):
        empty = build([], Collector(FROZEN_NOW))
        assert empty.provenance is not None
        fixed = _size(empty.provenance)
        need = settings.max_bets_per_user * line + fixed
        assert need < collector.limit_for(operation), (operation, line, fixed, need)
        assert need > collector.MAX_PROVENANCE_BYTES


def test_an_account_at_the_bet_limit_with_the_widest_text_gets_its_summary(
    client: TestClient,
) -> None:
    """Through the API: ``max_bets_per_user`` settled bets whose league, sportsbook and
    market are the widest text the columns hold. The summary and the analytics answer with
    provenance (more than 4 MiB of it), and the provenance reproduces the totals."""
    from sqlalchemy import insert

    from oddvex_api.db import Bet, BetLeg
    from oddvex_api.provenance.replay import extract, plain, reproduce, same

    headers = auth_headers(client)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    me = client.get("/v1/me", headers=headers).json()
    when = datetime(2026, 3, 1, 12, tzinfo=UTC)
    bets, legs = [], []
    for i in range(settings.max_bets_per_user):
        bet_id = f"{i:032x}"
        bets.append(
            {
                "id": bet_id,
                "user_id": me["id"],
                "bet_type": "straight",
                "status": "settled",
                "result": "won" if i % 2 else "lost",
                "sport": "\x02" * 32,
                "sportsbook": "B" + "\x01" * 79,
                "stake": Decimal("10.00"),
                "odds_decimal": Decimal("2.000000"),
                "odds_source": "legs",
                "payout": Decimal("20.00") if i % 2 else Decimal("0.00"),
                "profit": Decimal("10.00") if i % 2 else Decimal("-10.00"),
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
                "result": "won" if i % 2 else "lost",
            }
        )
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(insert(Bet), bets)
        db.execute(insert(BetLeg), legs)
        db.commit()
    set_flag_on(client)
    for path in ("/v1/bets/summary", "/v1/bets/analytics"):
        assert client.get(path, headers=headers).status_code == 200
        answered = client.get(path, headers=headers, params=PROVENANCE)
        assert answered.status_code == 200, (path, answered.text[:300])
        body = answered.json()
        size = len(json.dumps(body["provenance"], separators=(",", ":"), ensure_ascii=False))
        assert collector.MAX_PROVENANCE_BYTES < size < collector.WHOLE_ACCOUNT_PROVENANCE_BYTES
        carrier = {k: v for k, v in body.items() if k != "provenance"}
        for field, value in reproduce(body["provenance"]).items():
            assert same(value, extract(plain(carrier), field)), (path, field)


def test_each_refusal_names_only_parameters_its_operation_has(client: TestClient) -> None:
    """The 422 text of every in-scope operation names a parameter only when the operation
    takes it; the others say the request without provenance still answers."""
    from .provenance_support import IN_SCOPE_OPERATIONS

    doc = client.app.openapi()  # type: ignore[attr-defined]
    parameters: dict[str, set[str]] = {}
    for item in doc["paths"].values():
        for operation in item.values():
            parameters[operation["operationId"]] = {
                p["name"] for p in operation.get("parameters", []) if p["in"] == "query"
            }
    for operation in IN_SCOPE_OPERATIONS:
        narrowing = set(collector.NARROWING_PARAMETERS.get(operation, ()))
        assert narrowing <= parameters[operation] - {"provenance"}, operation
        hint = collector.hint_for(operation)
        named = {word.strip(".,") for word in hint.split()} & (
            parameters[operation] - {"provenance"}
        )
        assert named == narrowing, (operation, hint)
        if not narrowing:
            assert hint.endswith("The same request without provenance still answers."), operation
    assert set(collector.NARROWING_PARAMETERS) <= set(IN_SCOPE_OPERATIONS)
    # The bet list names every filter that shortens its page, not only limit.
    assert collector.hint_for("list_bets") == (
        "Narrow the request with status, sport, market, sportsbook, bet_type or limit."
    )
    message = ProvenanceTooLarge(1, "get_bet_summary").message
    assert "limit" not in message and "more bets than one answer" in message


# ------------------------------------------------------------------- rates
def test_provenance_requests_are_rate_limited_per_address(make_app: AppFactory) -> None:
    app = make_app(rate_limit_enabled=True, rate_limit_provenance_per_minute=2)
    with TestClient(app) as client:
        set_flag_on(client)
        assert client.get(ODDS, params=PROVENANCE).status_code == 200
        assert client.get(ODDS, params=PROVENANCE).status_code == 200
        limited = client.get(ODDS, params=PROVENANCE)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert "Retry-After" in limited.headers
        # Requests without the parameter are not counted against it.
        assert client.get(ODDS).status_code == 200


def test_the_rate_limit_runs_before_the_flag_read(
    make_app: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the flag off, a caller sending the parameter cannot make the flag read (a
    database session) run more often than the per-address rate: the limit is checked
    first, so past it the answer is 429 and the database is not touched."""
    from oddvex_api.provenance import deps

    reads: list[bool] = []
    original = deps._flag_is_on

    def counted(app: Any) -> bool:
        reads.append(True)
        return original(app)

    monkeypatch.setattr(deps, "_flag_is_on", counted)
    app = make_app(rate_limit_enabled=True, rate_limit_provenance_per_minute=2)
    with TestClient(app) as client:
        statuses = [client.get(ODDS, params=PROVENANCE).status_code for _ in range(5)]
    assert statuses == [404, 404, 429, 429, 429]
    assert len(reads) == 2


# -------------------------------------------------------------- build slots
class _Watch:
    """ASGI wrapper recording the free build slots when the response starts."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.state = app.state
        self.free_at_start: list[int] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def watched(message: Any) -> None:
            if message["type"] == "http.response.start" and scope["type"] == "http":
                slots = getattr(self.app.state, "provenance_slots", None)
                if slots is not None:
                    self.free_at_start.append(slots.value)
            await send(message)

        await self.app(scope, receive, watched)


def test_build_slot_is_released_before_the_body_is_sent(app: Any) -> None:
    watch = _Watch(app)
    with TestClient(watch) as client:  # type: ignore[arg-type]
        set_flag_on(client)
        for path in (ODDS, "/v1/props", "/v1/events"):
            assert client.get(path, params=PROVENANCE).status_code == 200
    assert watch.free_at_start == [4, 4, 4]


def test_a_full_build_slot_answers_429_after_its_wait(make_app: AppFactory) -> None:
    app = make_app(provenance_builds_at_once=1, provenance_build_wait_seconds=0)
    with TestClient(app) as client:
        set_flag_on(client)
        assert client.get(ODDS, params=PROVENANCE).status_code == 200
        app.state.provenance_slots.acquire_nowait()
        busy = client.get(ODDS, params=PROVENANCE)
        assert busy.status_code == 429
        assert busy.json()["error"]["code"] == "provenance_busy"
        assert busy.headers["Retry-After"] == "1"
        # The plain request needs no slot.
        assert client.get(ODDS).status_code == 200
        app.state.provenance_slots.release()
        assert client.get(ODDS, params=PROVENANCE).status_code == 200


def test_held_bet_streams_do_not_block_other_callers(make_app: AppFactory) -> None:
    """The streamed bet list takes no build slot: with every slot taken it still answers,
    while a slotted route answers 429."""
    app = make_app(provenance_builds_at_once=1, provenance_build_wait_seconds=0)
    with TestClient(app) as client:
        set_flag_on(client)
        headers = auth_headers(client)
        created = client.post(
            "/v1/bets",
            json={
                "bet_type": "straight",
                "legs": [{"selection": "A", "market": "moneyline", "odds": -110}],
                "stake": 5,
                "sportsbook": "Kestrel Bets",
            },
            headers=headers,
        ).json()
        assert client.get(ODDS, params=PROVENANCE).status_code == 200
        app.state.provenance_slots.acquire_nowait()
        for _ in range(4):
            listed = client.get("/v1/bets", headers=headers, params=PROVENANCE)
            assert listed.status_code == 200
            assert "provenance" in listed.json()[0]
        assert (
            client.get(f"/v1/bets/{created['id']}", headers=headers, params=PROVENANCE).status_code
            == 429
        )
        app.state.provenance_slots.release()
        assert app.state.provenance_slots.value == 1


def test_twelve_parallel_odds_requests_all_answer(client: TestClient) -> None:
    """One odds page load: 1 + 12 requests at once from one address. Four build at a time;
    the others wait for a slot instead of being refused."""
    set_flag_on(client)
    paths = ["/v1/events"] + [ODDS] * 12
    with ThreadPoolExecutor(max_workers=13) as pool:
        statuses = list(pool.map(lambda p: client.get(p, params=PROVENANCE).status_code, paths))
    assert statuses == [200] * 13
    assert client.app.state.provenance_slots.value == 4  # type: ignore[attr-defined]


# ------------------------------------------------------------------- memory
def test_provenance_memory_of_the_prop_board(client: TestClient) -> None:
    """Memory the unfiltered prop board's rows retain with provenance beyond the plain rows
    (synthetic data, 304 rows): 3.85 MB measured on the development machine, bound 5 MB.
    The game logs are cached first, so neither build counts filling the cache."""
    from oddvex_api.board import Board
    from oddvex_api.provenance.collector import NO_PROVENANCE

    state = client.app.state  # type: ignore[attr-defined]
    Board(state.provider, state.settings, state.cache)._props_board(None, None)

    def retained(prov: Any) -> int:
        tracemalloc.start()
        try:
            before = tracemalloc.get_traced_memory()[0]
            rows = Board(state.provider, state.settings, state.cache, prov)._props_board(None, None)
            after = tracemalloc.get_traced_memory()[0]
        finally:
            tracemalloc.stop()
        assert rows
        return after - before

    plain = retained(NO_PROVENANCE)
    with_provenance = retained(Collector(FROZEN_NOW))
    assert 0 < with_provenance - plain < 5_000_000, (plain, with_provenance)
