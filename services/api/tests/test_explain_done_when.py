"""F07, the "Done when" line: "every numeric field on the odds, value, prop and tracker
screens opens an explanation whose inputs reproduce the displayed value".

The API half. Every ``BASELINE_CASES`` request (the four screens' APIs and the
calculators) is recorded once with ``provenance=true`` and both flags on. For every bound
number of every carrier, at every element that is not null, the explanation is built as
the routes build it, and its own ``record`` is replayed independently and compared with the
response body (not with the explanation's ``value``). The same is then done through the
routes for one element per pattern and one plotted series per list pattern, and for the
tracker through ``POST /v1/bets/explain``. Synthetic provider, frozen clocks.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from oddvex_api.explain import build as explain_build
from oddvex_api.explain import presenters
from oddvex_api.explain.carriers import carrier_models
from oddvex_api.explain.paths import indices, pattern, select
from oddvex_api.provenance.replay import extract, plain, reproduce, same
from oddvex_api.provenance.schemas import ProvenanceOut

from .explain_support import (
    TRACKER_SOURCES,
    Recorded,
    concrete,
    explain_body,
    recording,
    series_paths,
)
from .provenance_support import Carrier, leaves

_NUMBER = ("derived", "quoted", "entered", "setting")


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Recorded]:
    with recording(tmp_path_factory) as found:
        yield found


def numbers_of(recorded: Recorded, carrier: Carrier) -> list[str]:
    """The bound numeric patterns of a carrier, from the published schema."""
    return [
        path
        for path, spec in leaves(recorded.doc, carrier)
        if spec is not None and spec["kind"] in _NUMBER
    ]


def _replayed(record: dict[str, Any], memo: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``reproduce`` of a record, memoised on the record's own JSON text (the test's
    memo: one replay per distinct record, never trusting the explanation's indexes)."""
    key = json.dumps(record, sort_keys=True)
    if key not in memo:
        memo[key] = reproduce(record)
    return memo[key]


def _sub_object(record: dict[str, Any], provenance: dict[str, Any]) -> bool:
    """Whether ``record`` is a part of ``provenance``: the same input values and the same
    calls up to re-indexing (links mapped to the same calls)."""
    if any(
        not same(value, provenance["inputs"].get(name)) for name, value in record["inputs"].items()
    ):
        return False
    calls = provenance["calls"]
    mapping: dict[int, int] = {}
    for new, call in enumerate(record["calls"]):
        matches = [
            old
            for old, candidate in enumerate(calls)
            if old not in mapping.values()
            and all(
                candidate.get(k) == call.get(k)
                for k in ("method", "version", "inputs", "args", "as_of")
            )
            and {
                name: [mapping.get(src), out]
                for name, (src, out) in (call.get("links") or {}).items()
            }
            == {name: [src, out] for name, (src, out) in (candidate.get("links") or {}).items()}
        ]
        if not matches:
            return False
        mapping[new] = matches[0]
    return True


def check_answer(
    answer: dict[str, Any], carrier: Carrier, path: str, memo: dict[str, dict[str, Any]]
) -> list[str]:
    """What is wrong with one explanation, read from its JSON alone."""
    where = f"{carrier.case} {carrier.where} {carrier.model}.{path}"
    field = carrier.provenance["fields"][pattern(path)]
    if "unrecorded" in field:
        ok = answer["unrecorded"] == field["unrecorded"] and answer["record"] is None
        return [] if ok else [f"{where}: marker answer expected"]
    problems = []
    record = answer["record"]
    if record is None:
        return [f"{where}: no record"]
    expected = select(_replayed(record, memo)[pattern(path)], indices(path))
    if not same(plain(expected), plain(_shown(carrier, path))):
        problems.append(f"{where}: the record does not reproduce the shown value")
    if not _sub_object(record, carrier.provenance):
        problems.append(f"{where}: the record is not part of the carrier's provenance")
    if len(answer["summary"]) != 2 or not all(answer["summary"]) or not answer["formula"]:
        problems.append(f"{where}: two lines and a formula expected")
    names = [item["name"] for item in answer["inputs"]]
    if names != list(record["inputs"]):
        problems.append(f"{where}: one input entry per record input expected, got {names}")
    for item in answer["inputs"]:
        value = record["inputs"][item["name"]]
        if isinstance(value, list):
            if len(item["rows"]) + item["more"] != len(value) or len(item["rows"]) > 100:
                problems.append(f"{where}: {item['name']} rows {len(item['rows'])}+{item['more']}")
        elif not item["rows"] or item["more"]:
            problems.append(f"{where}: {item['name']} has no rows")
    loose = unverbatim(answer)
    if loose:
        problems.append(f"{where}: numbers not written as recorded: {loose[:5]}")
    books: list[str] = []
    for name, value in record["inputs"].items():
        if name in presenters.MARKET_INPUTS:
            for entry in value:
                if entry[0] not in books:
                    books.append(entry[0])
    if [book["key"] for book in answer["source_books"]] != books:
        problems.append(f"{where}: source books differ from the record's market inputs")
    return problems


_TIME = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)? UTC")
_TOKEN = re.compile(r"(?<![\w.@])[-+]?\d[\d./]*(?![\w])")


def _leaf_texts(value: Any, into: set[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _leaf_texts(item, into)
    elif isinstance(value, list):
        for item in value:
            _leaf_texts(item, into)
    elif isinstance(value, str):
        into.add(value)
        into.add(presenters.when(value))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        into.add(json.dumps(value))


def unverbatim(answer: dict[str, Any]) -> list[str]:
    """Numbers in the rows that are not written exactly as recorded: every time in a row
    is a recorded time, and every other numeric token is the JSON text of a leaf of the
    record's inputs or of a call's arguments. A presenter that converts or rounds fails."""
    leaves: set[str] = set()
    record = answer["record"]
    _leaf_texts(record["inputs"], leaves)
    for call in record["calls"]:
        _leaf_texts(call.get("args") or {}, leaves)
    rows = [row for item in answer["inputs"] for row in item["rows"]] + answer["arguments"]
    found = []
    for row in rows:
        for part in (row["label"], row["value"]):
            for moment in _TIME.findall(part):
                if moment not in leaves:
                    found.append(moment)
            for token in _TOKEN.findall(_TIME.sub(" ", part)):
                if token.rstrip(".") not in leaves:
                    found.append(token)
    return found


def _shown(carrier: Carrier, path: str) -> Any:
    return select(extract(carrier.body, pattern(path)), indices(path))


# ------------------------------------------------------------- the clause, API
def test_every_numeric_field_opens_an_explanation_whose_inputs_reproduce_it(
    recorded: Recorded,
) -> None:
    models = carrier_models()
    problems: list[str] = []
    explained = 0
    per_model: dict[str, int] = {}
    replays: dict[str, dict[str, Any]] = {}
    for carrier in recorded.all():
        provenance = ProvenanceOut.model_validate(carrier.provenance)
        memo: dict[Any, Any] = {}
        for number in numbers_of(recorded, carrier):
            for path, element in concrete(carrier.body, number):
                answer = explain_build.build(
                    provenance,
                    models[carrier.model],
                    path,
                    element,
                    book_names=recorded.book_names,
                    data_mode="synthetic",
                    include_record=True,
                    memo=memo,
                )
                problems += check_answer(
                    json.loads(answer.model_dump_json()), carrier, path, replays
                )
                explained += 1
                per_model[carrier.model] = per_model.get(carrier.model, 0) + 1
    assert problems == []
    # Every carrier model of the four screens and the calculators was explained.
    assert set(per_model) == {c.model for c in recorded.all()}, per_model
    assert explained > 5000, explained


# ------------------------------------------------------------- the routes
def test_the_routes_explain_one_element_of_every_declared_pattern(recorded: Recorded) -> None:
    """One element per (case, carrier model, pattern) and one plotted series per list
    pattern, posted as a client posts it (the provenance after a JavaScript round trip,
    through the real body limit); each answer equals the pure build of the same input."""
    models = carrier_models()
    problems: list[str] = []
    posted = 0
    for name, case in recorded.cases.items():
        client = recorded.clients(case.clock)
        seen: set[tuple[str, str]] = set()
        for carrier in recorded.carriers[name]:
            for number in numbers_of(recorded, carrier):
                if (carrier.model, number) in seen:
                    continue
                elements = concrete(carrier.body, number)
                if not elements:
                    continue
                seen.add((carrier.model, number))
                picks = [elements[len(elements) // 2], *series_paths(carrier.body, number)[:1]]
                for path, shown in picks:
                    sent = explain_body(carrier, path, shown)
                    response = client.post("/v1/explain", json=sent)
                    posted += 1
                    if response.status_code != 200:
                        problems.append(
                            f"{name} {carrier.model}.{path}: "
                            f"{response.status_code} {response.text[:200]}"
                        )
                        continue
                    pure = explain_build.build(
                        ProvenanceOut.model_validate(sent["provenance"]),
                        models[carrier.model],
                        path,
                        sent["shown"],
                        book_names=recorded.book_names,
                        data_mode="synthetic",
                    )
                    if not same(response.json(), json.loads(pure.model_dump_json())):
                        problems.append(
                            f"{name} {carrier.model}.{path}: differs from the pure build"
                        )
    assert problems == []
    assert posted > 100, posted


def test_every_recorded_explain_body_is_under_48_kib(recorded: Recorded) -> None:
    """The largest body a client sends for a recorded screen (its biggest series) stays
    well inside the 128 KiB limit of the route; the measured largest is printed."""
    largest = (0, "")
    for carrier in recorded.all():
        if not carrier.provenance.get("tag"):
            continue
        for number in numbers_of(recorded, carrier):
            for path, shown in [
                *concrete(carrier.body, number)[:1],
                *series_paths(carrier.body, number),
            ]:
                size = len(json.dumps(explain_body(carrier, path, shown), separators=(",", ":")))
                largest = max(largest, (size, f"{carrier.case} {carrier.model}.{path}"))
    print(f"largest explain body: {largest[0]} bytes ({largest[1]})")
    assert 0 < largest[0] < 48 * 1024, largest


def test_tracker_figures_explain_from_the_account(recorded: Recorded) -> None:
    """Every bound number of a bet, the summary and the analytics, explained through
    ``POST /v1/bets/explain`` (the server rebuilds the figure from the account), equals the
    explanation built from the body the screen received; once the account changes, the
    figure the screen showed answers 409."""
    models = carrier_models()
    client = recorded.clients("frozen")
    problems: list[str] = []
    asked = 0
    for name, case in recorded.cases.items():
        if case.operation not in ("get_bet", *TRACKER_SOURCES) or case.captured:
            continue
        headers = recorded.accounts.headers[case.account or "main"]
        for carrier in recorded.carriers[name]:
            source = TRACKER_SOURCES.get(case.operation, "bet")
            for number in numbers_of(recorded, carrier):
                for path, shown in concrete(carrier.body, number):
                    body = {"source": source, "path": path, "shown": shown}
                    if source == "bet":
                        body["bet_id"] = carrier.body["id"]
                    response = client.post("/v1/bets/explain", json=body, headers=headers)
                    asked += 1
                    if response.status_code != 200:
                        problems.append(
                            f"{name} {path}: {response.status_code} {response.text[:200]}"
                        )
                        continue
                    pure = explain_build.build(
                        ProvenanceOut.model_validate(carrier.provenance),
                        models[carrier.model],
                        path,
                        shown,
                        book_names=recorded.book_names,
                        data_mode="synthetic",
                        body=carrier.body,
                    )
                    if not same(response.json(), json.loads(pure.model_dump_json())):
                        problems.append(f"{name} {path}: differs from the build of the body")
    assert problems == []
    assert asked > 100, asked

    # A pending bet is settled: the summary the screen showed no longer holds.
    summary = recorded.bodies["summary"]
    shown = summary["totals"]["staked"]
    main = recorded.accounts.headers["main"]
    pending = recorded.accounts.bets["pending_plain"]
    settled = client.post(
        f"/v1/bets/{pending}/settle",
        json={"result": "won", "settled_at": "2026-03-14T19:00:00Z"},
        headers=main,
    )
    assert settled.status_code == 200, settled.text
    stale = client.post(
        "/v1/bets/explain",
        json={"source": "summary", "path": "totals.staked", "shown": shown},
        headers=main,
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "explanation_mismatch"
