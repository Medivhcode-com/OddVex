"""P0.2, the "Done when" line: "the odds, value, prop and tracker APIs return provenance for
each numeric field and a test reproduces each number from it".

Every ``BOUND_CASES`` request is sent once with ``provenance=true`` and the flag on (the
tracker accounts are written with the parameter too); the module's tests read those
responses. Synthetic provider, frozen clocks, explicit fixture times: nothing here reads the
wall clock.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.config import Settings
from oddvex_api.main import create_app
from oddvex_api.provenance import codecs, registry
from oddvex_api.provenance.bindings import REQUEST_OPTIONS, SCOPE_OPERATIONS, bound_paths
from oddvex_api.provenance.replay import CannotReproduce, extract, plain, reproduce, same
from oddvex_api.providers import SyntheticProvider

from .conftest import EXTERNAL_DATABASE_URL, _reset_external_database
from .provenance_support import (
    BASELINE_CASES,
    DOLLAR_CASES,
    DOLLARS,
    FROZEN_NOW,
    IN_SCOPE_OPERATIONS,
    ITEM_CASES,
    ITEM_OPERATIONS,
    LATER_NOW,
    SEED,
    Accounts,
    Carrier,
    Case,
    build_item_accounts,
    build_tracker_accounts,
    carriers_of,
    flagged_clients,
    leaves,
    run_case,
    set_flag_on,
)
from .records_support import RECORDS_CASES, prepare_records
from .scorecard_support import PROVENANCE_CASES as SCORECARD_CASES
from .scorecard_support import seed_provenance_cases

#: F15: ``get_bet_tag_results`` joined the scope after P0.2, behind ``bet_tags``. Its case
#: reads an account written from the bet tags results fixture (:func:`build_tags_account`).
#: There is no baseline file for it: its default answer is recorded beside it.
TAG_CASES: list[Case] = [
    Case("bet_tag_results", "get_bet_tag_results", path="/v1/bet-tags/results", account="tags")
]
#: The cases whose carriers are bound (all of them once the build is complete), and the
#: cases of the operations feature items added to the scope (F01, F03), and the cases F05
#: adds (its records report), F12's open scorecard reads and F15's results by tag, which
#: have no pre-P0.2 baseline file and are compared with this build's own default answers.
BOUND_CASES: list[Case] = [
    *BASELINE_CASES,
    *ITEM_CASES,
    *RECORDS_CASES,
    *SCORECARD_CASES,
    *TAG_CASES,
]
_ITEM_NAMES = {case.name for case in ITEM_CASES}
PROVENANCE = {"provenance": "true"}
#: F06: the Dollar View cases join the recording, with both options, as ``dollars_<case>``,
#: on accounts of their own written with both options.
DOLLAR_PREFIX = "dollars_"
_CLOCKS = {"frozen": FROZEN_NOW, "later": LATER_NOW}


@dataclass
class Recorded:
    doc: dict[str, Any]
    cases: dict[str, Case]
    bodies: dict[str, Any]
    carriers: dict[str, list[Carrier]]
    #: The default answers (without the parameter) of the ``ITEM_CASES``.
    item_defaults: dict[str, Any]
    accounts: Accounts
    frozen: TestClient
    #: The default body (no parameter) of each case without a baseline file.
    defaults: dict[str, Any]
    #: Each non-captured Dollar View case without ``provenance`` (F06).
    dollar_plain: dict[str, Any]
    #: The default answers (without the parameter) of the ``TAG_CASES`` (F15).
    tag_defaults: dict[str, Any]


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Recorded]:
    folder = tmp_path_factory.mktemp("provenance")
    if EXTERNAL_DATABASE_URL:
        _reset_external_database(EXTERNAL_DATABASE_URL)
    counter = iter(range(100))

    def make_app(**overrides: Any) -> Any:
        provider = overrides.pop("provider")
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            env="test",
            database_url=EXTERNAL_DATABASE_URL or f"sqlite:///{folder}/p-{next(counter)}.db",
            rate_limit_enabled=False,
            log_level="WARNING",
            **overrides,
        )
        return create_app(settings, provider=provider)

    with flagged_clients(make_app) as clients:
        frozen = clients("frozen")
        accounts = build_tracker_accounts(frozen, PROVENANCE)
        build_item_accounts(frozen, accounts)
        prepare_records(frozen, accounts.headers["main"])
        seed_provenance_cases(frozen, accounts, FROZEN_NOW)
        build_tags_account(frozen, accounts)
        doc = frozen.app.openapi()  # type: ignore[attr-defined]
        bodies: dict[str, Any] = {}
        carriers: dict[str, list[Carrier]] = {}
        defaults: dict[str, Any] = {}
        for case in BOUND_CASES:
            status, content = run_case(case, clients(case.clock), accounts, PROVENANCE)
            assert status in (200, 201), (case.name, status, content[:400])
            bodies[case.name] = json.loads(content)
            carriers[case.name] = carriers_of(doc, case.name, case.operation, bodies[case.name])
        item_defaults: dict[str, Any] = {}
        for case in ITEM_CASES:
            status, content = run_case(case, clients(case.clock), accounts)
            assert status == 200, (case.name, status, content[:400])
            item_defaults[case.name] = json.loads(content)
        defaults = {
            case.name: json.loads(run_case(case, clients(case.clock), accounts)[1])
            for case in RECORDS_CASES
        }
        for case in SCORECARD_CASES:
            status, content = run_case(case, clients(case.clock), accounts)
            assert status == 200, (case.name, status, content[:400])
            defaults[case.name] = json.loads(content)
        tag_defaults: dict[str, Any] = {}
        for case in TAG_CASES:
            status, content = run_case(case, clients(case.clock), accounts)
            assert status == 200, (case.name, status, content[:400])
            tag_defaults[case.name] = json.loads(content)
        cases = {c.name: c for c in BOUND_CASES}
        # F06: the Dollar View cases with both options, on their own accounts.
        for clock in ("frozen", "later"):
            set_flag_on(clients(clock), "dollar_view")
        both = {**PROVENANCE, **DOLLARS}
        dollar_accounts = build_tracker_accounts(frozen, both, prefix=DOLLAR_PREFIX)
        dollar_plain: dict[str, Any] = {}
        for case in DOLLAR_CASES:
            name = DOLLAR_PREFIX + case.name
            status, content = run_case(case, clients(case.clock), dollar_accounts, both)
            assert status in (200, 201), (name, status, content[:400])
            bodies[name] = json.loads(content)
            carriers[name] = carriers_of(doc, name, case.operation, bodies[name])
            cases[name] = case
            if case.captured is None:
                status, content = run_case(case, clients(case.clock), dollar_accounts, DOLLARS)
                assert status in (200, 201), (name, status)
                dollar_plain[name] = json.loads(content)
        yield Recorded(
            doc,
            cases,
            bodies,
            carriers,
            item_defaults,
            accounts,
            frozen,
            defaults,
            dollar_plain,
            tag_defaults,
        )


def build_tags_account(client: TestClient, accounts: Accounts) -> None:
    """F15: ``bet_tags`` on, and the account of ``results_account.json`` written through the
    API with the parameter. Its times move 19 days later, so that every one lies in the 31
    days before ``FROZEN_NOW`` (the fixture's own run from 2026-02-01 to 2026-02-22)."""
    from datetime import timedelta

    from .bet_tags_support import fixture, set_flags
    from .provenance_support import _sign_in

    def later(body: dict[str, Any]) -> dict[str, Any]:
        moved = dict(body)
        for key in ("placed_at", "settled_at"):
            if moved.get(key):
                moment = datetime.fromisoformat(moved[key].replace("Z", "+00:00"))
                moved[key] = (moment + timedelta(days=19)).isoformat().replace("+00:00", "Z")
        return moved

    set_flags(client.app, bet_tags=True)  # type: ignore[arg-type]
    headers = _sign_in(client, "fixture-tags@example.test")

    def call(method: str, path: str, status: int, body: dict[str, Any]) -> Any:
        response = client.request(method, path, params=PROVENANCE, json=body, headers=headers)
        assert response.status_code == status, (path, response.text)
        return response.json()

    doc = fixture("results_account.json")
    ids = {name: call("POST", "/v1/bet-tags", 201, {"name": name})["id"] for name in doc["tags"]}
    for bet in doc["bets"]:
        created = call("POST", "/v1/bets", 201, later(bet["create"]))
        call(
            "PUT", f"/v1/bets/{created['id']}/tags", 200, {"tag_ids": [ids[n] for n in bet["tags"]]}
        )
        if bet.get("settle"):
            call("POST", f"/v1/bets/{created['id']}/settle", 200, later(bet["settle"]))
    accounts.headers["tags"] = headers


def _all(recorded: Recorded) -> Iterator[Carrier]:
    for name in recorded.cases:
        yield from recorded.carriers[name]


# ------------------------------------------------- clause 1: provenance for each
def test_in_scope_routes_return_provenance_for_each_numeric_field(recorded: Recorded) -> None:
    problems: list[str] = []
    checked_per_case: dict[str, int] = {}
    for name, case in recorded.cases.items():
        clock = _CLOCKS[case.clock]
        count = 0
        for carrier in recorded.carriers[name]:
            prov = carrier.provenance
            calls = prov["calls"]
            if datetime.fromisoformat(prov["as_of"]) != clock:
                problems.append(f"{name} {carrier.where}: as_of {prov['as_of']}")
            for index, call in enumerate(calls):
                for input_name in call["inputs"]:
                    if input_name not in prov["inputs"]:
                        problems.append(f"{name} {carrier.where}: input {input_name} missing")
                for source, output in (call.get("links") or {}).values():
                    if (
                        not (0 <= source < index)
                        or output
                        not in registry.get(
                            calls[source]["method"], calls[source]["version"]
                        ).outputs
                    ):
                        problems.append(f"{name} {carrier.where}: bad link in call {index}")
                if "as_of" in call and datetime.fromisoformat(call["as_of"]) != FROZEN_NOW:
                    # Every fixture write ran at FROZEN_NOW, so every stored call did.
                    problems.append(f"{name} {carrier.where}: stored as_of {call['as_of']}")
            for path, spec in leaves(recorded.doc, carrier):
                count += 1
                field = prov["fields"].get(path)
                where = f"{name} {carrier.where} {carrier.model}.{path}"
                if field is None:
                    problems.append(f"{where}: no provenance")
                    continue
                if "unrecorded" in field:
                    if spec is None or not spec.get("stored"):
                        problems.append(f"{where}: a marker on a field that is not stored")
                    continue
                call = calls[field["call"]]
                method = registry.get(call["method"], call["version"])
                if field["output"] not in method.outputs:
                    problems.append(f"{where}: {field['output']} is not an output")
                if spec is not None and call["method"] not in spec["methods"]:
                    problems.append(f"{where}: {call['method']} is not declared for it")
        checked_per_case[name] = count
    assert problems == []
    assert all(count > 0 for count in checked_per_case.values()), checked_per_case
    assert {recorded.cases[n].operation for n in checked_per_case} == {
        *IN_SCOPE_OPERATIONS,
        *ITEM_OPERATIONS,
        *(case.operation for case in RECORDS_CASES),
        *(case.operation for case in SCORECARD_CASES),
        *(case.operation for case in TAG_CASES),
    }
    assert {recorded.cases[n].operation for n in checked_per_case} == SCOPE_OPERATIONS


# ------------------------------------------------- clause 2: reproduce each number
def test_each_number_reproduces_from_its_provenance_alone(
    recorded: Recorded, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.orm import Session

    from oddvex_api import board, cache

    def unreachable(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("reproduction must read nothing but the provenance object")

    monkeypatch.setattr(SyntheticProvider, "__init__", unreachable)
    monkeypatch.setattr(board.Board, "__init__", unreachable)
    monkeypatch.setattr(cache, "cached", unreachable)
    monkeypatch.setattr(board, "cached", unreachable)
    monkeypatch.setattr(Session, "execute", unreachable)
    problems: list[str] = []
    numbers = 0
    for carrier in _all(recorded):
        prov = json.loads(json.dumps(carrier.provenance))
        try:
            expected = reproduce(prov)
        except CannotReproduce as exc:
            problems.append(f"{carrier.case} {carrier.where}: {exc}")
            continue
        for path, value in expected.items():
            numbers += 1
            if not same(value, extract(plain(carrier.body), path)):
                problems.append(f"{carrier.case} {carrier.where} {path}: does not reproduce")
    assert problems == []
    assert numbers > 1000


def test_replay_imports_only_the_registry_and_quant() -> None:
    import ast

    from oddvex_api.provenance import methods, registry, replay, samplers

    allowed = {"__future__", "json", "typing", "random", "decimal", "collections", "dataclasses"}
    for module, package_ok in (
        (replay, {".", "methods", "registry"}),
        (registry, set()),
        (methods, {"..quant", "samplers", "registry", "."}),
        (samplers, set()),
    ):
        tree = ast.parse(Path(module.__file__ or "").read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                name = ("." * node.level) + (node.module or "")
                if node.level:
                    assert name in package_ok or (node.module or "") in package_ok, (
                        module.__name__,
                        name,
                    )
                else:
                    assert name.split(".")[0] in allowed | {"datetime"}, (module.__name__, name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in allowed, (module.__name__, alias.name)


# ------------------------------------------------- both: inputs are the records
def _provider(clock: str) -> SyntheticProvider:
    moment = _CLOCKS[clock]
    return SyntheticProvider(seed=SEED, clock=lambda: moment)


def _expected_board_inputs(
    provider: SyntheticProvider, carrier: Carrier, case: Case
) -> dict[str, Any]:
    body = carrier.body
    prov = carrier.provenance
    found: dict[str, Any] = {}
    if carrier.model in ("EventSummaryOut", "EventDetailOut"):
        event = provider.get_event(body["id"])
        assert event is not None
        # A final event shows no best moneyline: no quotes are read for it.
        found["quotes"] = (
            []
            if event.status == "final"
            else codecs.quotes(provider.get_odds(event.id, "moneyline"))
        )
        found["event"] = codecs.event(event)
    elif carrier.model in ("EventOddsOut", "ValueRowOut"):
        found["quotes"] = codecs.quotes(provider.get_odds(body["event"]["id"], body["market"]))
    elif carrier.model == "LineHistoryOut":
        found["series"] = codecs.series(
            provider.get_line_history(body["event"]["id"], body["market"])
        )
    elif carrier.model == "PlayerPropsOut":
        player = body["player"]["id"]
        market = body["market"]
        offers = provider.get_prop_offers(player, market) if body["next_event"] else []
        found["offers"] = codecs.offers(offers)
        found["log"] = codecs.game_log(provider.get_player_game_log(player), market)
    elif carrier.model == "TrendStressOut":
        player = case.path.rsplit("/", 2)[1]
        market = case.params["market"]
        found["offers"] = codecs.offers(provider.get_prop_offers(player, market))
        found["trend_log"] = codecs.trend_log(provider.get_player_game_log(player), market)
    elif carrier.model == "PropBoardRowOut":
        player = body["player"]["id"]
        market = body["market"]
        found["offers"] = codecs.offers(
            o for o in provider.get_prop_offers(player) if o.market == market
        )
        values = [e[3] for e in codecs.game_log(provider.get_player_game_log(player), market)]
        found["recent_values"] = values[:10]
    if "clock" in prov["inputs"]:
        assert prov["inputs"]["clock"]["now"] == codecs.iso(_CLOCKS[case.clock])
    return found


def _bet_inputs(recorded: Recorded) -> dict[str, dict[str, Any]]:
    """Each bet's ``bet`` input, read by a query of its own."""
    from oddvex_api.db import Bet, BetLeg

    factory = recorded.frozen.app.state.session_factory  # type: ignore[attr-defined]
    found: dict[str, dict[str, Any]] = {}
    with factory() as db:
        for bet in db.execute(
            select(Bet.id, Bet.stake, Bet.odds_decimal, Bet.odds_source, Bet.status, Bet.result)
        ):
            found[bet.id] = {
                "stake": codecs.number(bet.stake),
                "price": codecs.number(bet.odds_decimal),
                "price_source": bet.odds_source,
                "status": bet.status,
                "result": bet.result,
                "legs": [],
            }
        for leg in db.execute(
            select(
                BetLeg.bet_id,
                BetLeg.position,
                BetLeg.odds_decimal,
                BetLeg.closing_odds_decimal,
                BetLeg.line,
                BetLeg.result,
            ).order_by(BetLeg.bet_id, BetLeg.position)
        ):
            found[leg.bet_id]["legs"].append(
                [
                    leg.position,
                    codecs.number(leg.odds_decimal),
                    codecs.number(leg.closing_odds_decimal),
                    codecs.number(leg.line),
                    leg.result,
                ]
            )
    return found


def test_recorded_inputs_are_the_provider_records(recorded: Recorded) -> None:
    problems: list[str] = []
    bets = _bet_inputs(recorded)
    compared = 0
    for name, case in recorded.cases.items():
        provider = _provider(case.clock)
        for carrier in recorded.carriers[name]:
            inputs = carrier.provenance["inputs"]
            if case.tracker or case.operation.startswith("quant_"):
                if carrier.model == "BetOut" and case.captured is None:
                    expected = {"bet": bets[carrier.body["id"]]}
                else:
                    continue
            else:
                expected = _expected_board_inputs(provider, carrier, case)
            for input_name, value in expected.items():
                compared += 1
                if not same(plain(value), inputs.get(input_name)):
                    problems.append(f"{name} {carrier.where} {carrier.model}: {input_name}")
    assert problems == []
    assert compared > 500


def test_summary_facts_are_the_stored_rows(recorded: Recorded) -> None:
    """The ``facts`` of the summary and the analytics: one line per bet of the account,
    each line's columns as stored, each CLV the bet's own ``tracker.bet_clv``."""
    bets = _bet_inputs(recorded)
    for name in ("summary", "analytics"):
        (carrier,) = recorded.carriers[name]
        facts = carrier.provenance["inputs"]["facts"]
        assert facts, name
        for line in facts:
            stored = bets[line[0]]
            assert line[1] == stored["status"] and line[2] == stored["result"], name
            assert line[6] == stored["stake"], name
            assert line[12] == registry.run("tracker.bet_clv", 1, bet=stored)["clv"], name


# ------------------------------------------------- markers and coverage
def test_standard_fixtures_have_no_unrecorded_marker(recorded: Recorded) -> None:
    marked = [
        f"{c.case} {c.where} {path}"
        for c in _all(recorded)
        for path, field in c.provenance["fields"].items()
        if "unrecorded" in field
    ]
    assert marked == []


def test_fixtures_exercise_every_declared_field_and_method(recorded: Recorded) -> None:
    from .test_provenance_walker import _carrier_models, _scope_schemas

    schemas = recorded.doc["components"]["schemas"]
    reachable = {
        name
        for name in _scope_schemas(recorded.doc)
        if "provenance" in schemas[name].get("properties", {})
    }
    models = {name: cls for name, cls in _carrier_models().items() if name in reachable}
    assert set(models) == reachable
    seen: dict[str, set[str]] = {}
    methods: set[str] = set()
    for carrier in _all(recorded):
        prov = carrier.provenance
        # Every call is used by a field or by a link (``seal`` checks it): stored calls
        # are reached through the links of the display calls.
        methods.update(call["method"] for call in prov["calls"])
        for path in prov["fields"]:
            value = extract(carrier.body, path)
            if _has_value(value):
                seen.setdefault(carrier.model, set()).add(path)
    missing = [
        f"{model}.{bound.path}"
        for model, cls in models.items()
        for bound in bound_paths(cls)
        if bound.role == "number" and bound.path not in seen.get(model, set())
    ] + [
        # F06: every number declared for an option, seen in the Dollar View cases.
        f"{model}.{bound.path} (with dollar_view)"
        for model, cls in models.items()
        for bound in bound_paths(cls, REQUEST_OPTIONS)
        if bound.role == "number"
        and bound.requested is not None
        and bound.path not in seen.get(model, set())
    ]
    assert not missing, " ".join(missing)
    unbound = sorted(set(registry.CURRENT) - methods)
    assert unbound == []


def _has_value(value: Any) -> bool:
    if isinstance(value, list):
        return any(_has_value(item) for item in value)
    return value is not None


def _without_provenance(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_provenance(v) for k, v in value.items() if k != "provenance"}
    if isinstance(value, list):
        return [_without_provenance(item) for item in value]
    return value


def test_body_without_provenance_members_equals_the_default_body(recorded: Recorded) -> None:
    """The number served is the number explained: with every ``provenance`` member taken
    out, each answer (and each write of the account, made with the parameter) is the
    default answer of the baseline (for an item case, and for F05's and F12's cases, which
    have no baseline file: the same build's default answer, the same request without the
    parameter)."""
    from .provenance_support import baseline_path, normalize

    different = []
    for name, case in recorded.cases.items():
        body = _without_provenance(recorded.bodies[name])
        if name.startswith(DOLLAR_PREFIX):
            # F06: a Dollar View answer with provenance is the same answer without it.
            if case.captured is None and body != recorded.dollar_plain[name]:
                different.append(name)
            continue
        if name in _ITEM_NAMES:
            # Added after the baseline was recorded: the same build's default answer.
            if body != recorded.item_defaults[name]:
                different.append(name)
            continue
        if case.tracker:
            body = normalize(body)
        if name in recorded.tag_defaults:
            # F15: the same build's default answer, normalised as the body is.
            if body != normalize(recorded.tag_defaults[name]):
                different.append(name)
        elif name in recorded.defaults:
            if body != recorded.defaults[name]:
                different.append(name)
        elif body != json.loads(baseline_path(case).read_bytes()):
            different.append(name)
    assert different == []
    assert len(recorded.dollar_plain) > 30
    assert set(recorded.defaults) == {case.name for case in (*RECORDS_CASES, *SCORECARD_CASES)}


def test_provenance_times_of_the_tracker_come_from_the_frozen_clock(recorded: Recorded) -> None:
    """Every time in a tracker answer's provenance (as-of times, stored computation times,
    placement and settlement times in the facts) lies in the 31 days before ``FROZEN_NOW``,
    so a write that fell back to the wall clock fails here."""
    import re
    from datetime import timedelta

    pattern = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
    earliest = FROZEN_NOW - timedelta(days=31)
    seen = 0
    for name, case in recorded.cases.items():
        # A slip check is signed in but reads the board, not the tracker: its inputs hold
        # game start times after the clock. The Leak Report's inputs hold archive capture
        # times and game starts, not tracker times.
        if not case.tracker or name in _ITEM_NAMES:
            continue
        for carrier in recorded.carriers[name]:
            for text in pattern.findall(json.dumps(carrier.provenance)):
                seen += 1
                moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
                assert earliest <= moment <= FROZEN_NOW, (name, text)
    assert seen > 50


def test_two_games_of_one_event_keep_their_own_labels(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each game of a player's log is labelled (date, opponent, home) from its own provider
    entry, also when two entries share an event id, with and without provenance."""
    from datetime import timedelta

    state = client.app.state  # type: ignore[attr-defined]
    provider = state.provider
    player = client.get("/v1/players", params={"league": "nba"}).json()[3]
    original = provider.get_player_game_log(player["id"])
    first, second = original[0], original[1]
    twin = second.model_copy(
        update={
            "event_id": first.event_id,
            "game_time": first.game_time - timedelta(days=3),
            "is_home": not first.is_home,
        }
    )
    log = [first, twin, *original[2:]]
    monkeypatch.setattr(provider, "get_player_game_log", lambda player_id: log)
    from .provenance_support import set_flag_on

    set_flag_on(client)
    path = f"/v1/players/{player['id']}/props"
    for params in ({"market": "rebounds"}, {"market": "rebounds", **PROVENANCE}):
        games = client.get(path, params=params).json()["game_log"]
        expected = [entry for entry in log if "rebounds" in entry.stats][: len(games)]
        assert [g["event_id"] for g in games[:2]] == [first.event_id, first.event_id]
        for game, entry in zip(games, expected, strict=True):
            assert game["date"] == entry.game_time.isoformat().replace("+00:00", "Z")
            assert game["is_home"] == entry.is_home
            assert game["opponent"]["id"] == entry.opponent_team_id
