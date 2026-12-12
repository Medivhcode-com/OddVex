"""P0.2: the walker over the published schema. What stops a number from shipping without
provenance.

It walks every schema reachable from a 2xx response of ``app.openapi()`` (which CI keeps
equal to the committed ``openapi.json``) and stops at a ``provenance`` property, so the
provenance schemas themselves are never walked.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from oddvex_api.provenance import registry
from oddvex_api.provenance.bindings import (
    BOUND_KINDS,
    EXEMPT_KINDS,
    OBJECT_NUMBERS,
    OUTSIDE_OPERATIONS,
    REQUEST_OPTIONS,
    SCOPE_OPERATIONS,
    bound_paths,
)

BACKLOG = Path(__file__).resolve().parents[3] / "docs" / "backlog" / "feature-backlog.md"

#: The closed list of in-scope numbers that carry no record (constitution of P0.2, 2.5).
EXEMPT = {
    ("PlayerOut", "jersey_number"): "identifier",
    ("PlayerDetailOut", "jersey_number"): "identifier",  # the same field, inherited
    ("AutoSettleOut", "checked"): "tally",
    ("ValueScreenOut", "min_edge"): "echo",
    ("BetLegOut", "position"): "identifier",
    ("CheckedLegOut", "position"): "identifier",
    ("SlipCheckOut", "stake"): "echo",
    ("BetDraftOut", "stake"): "echo",
    ("BetDraftLegOut", "line"): "echo",
    ("LegPlacementPriceOut", "position"): "identifier",
    ("CoverageOut", "run_id"): "identifier",
    # F12 open scorecards: ids and versions of series and records, and counts of stored
    # rows (the coverage of a series); no calculation.
    ("ScorecardRecordOut", "id"): "identifier",
    ("ScorecardRecordPageOut", "series_id"): "identifier",
    ("ScorecardRecordPageOut", "next_before"): "identifier",
    ("ScorecardSeriesBriefOut", "id"): "identifier",
    ("ScorecardSeriesBriefOut", "signal_version"): "identifier",
    ("ScorecardSeriesBriefOut", "scoring_version"): "identifier",
    ("ScorecardSeriesBriefOut", "rules_version"): "identifier",
    ("ScorecardSeriesBriefOut", "records"): "tally",
    ("ScorecardSeriesBriefOut", "games_with_records"): "tally",
    ("ScorecardSeriesBriefOut", "games_considered"): "tally",
    **{
        ("ScorecardAbstentionsOut", name): "tally"
        for name in (
            "games_scored",
            "games_archive_pruned",
            "games_error",
            "games_no_live_capture",
            "games_listed_upcoming",
            "games_without_closing",
            "games_without_final",
            "games_with_capture_gaps",
            "captures_read",
            "captures_skipped",
            "outcome_checks",
            "outcome_abstentions",
            "flags_over_cap",
            "flag_errors",
        )
    },
    # F14: counts of the user's bets and of proposals.
    ("OnboardingProposalOut", "bets_considered"): "tally",
    ("OnboardingProposalOut", "books_already_held"): "tally",
    ("OnboardingProposalOut", "books_more"): "tally",
    ("OnboardingProposalOut", "teams_already_watched"): "tally",
    ("OnboardingProposalOut", "teams_more"): "tally",
    ("BookProposalOut", "bets"): "tally",
    ("UnmatchedSportsbookOut", "bets"): "tally",
    ("TeamProposalOut", "bets"): "tally",
}
#: The carriers whose numbers may be stored records (P0.2's bets; F12's scorecard records).
STORED_CARRIERS = {"BetOut", "ScorecardRecordOut"}
_SUBJECT_TYPES = {"string", "boolean", "integer"}


@pytest.fixture(scope="module")
def doc() -> dict[str, Any]:
    """The schema the application publishes (no database is touched to build it)."""
    from oddvex_api.config import Settings
    from oddvex_api.main import create_app

    settings = Settings(_env_file=None, env="test", database_url="sqlite://", log_level="WARNING")  # type: ignore[call-arg]
    return create_app(settings).openapi()


def _name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def _response_schemas(op: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for code, response in op.get("responses", {}).items():
        if code.startswith("2"):
            for content in response.get("content", {}).values():
                if "schema" in content:
                    yield content["schema"]


def _operations(doc: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for item in doc["paths"].values():
        for op in item.values():
            if isinstance(op, dict) and "operationId" in op:
                yield op["operationId"], op


def _refs(node: Any) -> Iterator[str]:
    """Every component a schema node names directly (through unions and arrays)."""
    if isinstance(node, dict):
        if "$ref" in node:
            yield _name(node["$ref"])
        for key in ("anyOf", "oneOf", "allOf"):
            for item in node.get(key, []):
                yield from _refs(item)
        if "items" in node:
            yield from _refs(node["items"])
        if isinstance(node.get("additionalProperties"), dict):
            yield from _refs(node["additionalProperties"])


def _types(node: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    if "type" in node:
        found.add(node["type"])
    for key in ("anyOf", "oneOf"):
        for item in node.get(key, []):
            found |= _types(item)
    if "items" in node:
        found |= _types(node["items"])
    return found


def _formats(node: dict[str, Any]) -> set[str]:
    found: set[str] = {node["format"]} if "format" in node else set()
    for key in ("anyOf", "oneOf"):
        for item in node.get(key, []):
            found |= _formats(item)
    if "items" in node:
        found |= _formats(node["items"])
    return found


def _numeric(prop: dict[str, Any]) -> bool:
    """A number, an object-valued number (``OBJECT_NUMBERS``: ``PriceOut``, F06's
    ``DollarsOut``), or decimal text (``format: decimal``, F05's ``Money``)."""
    return (
        bool(_types(prop) & {"number", "integer"})
        or "decimal" in _formats(prop)
        or bool(set(_refs(prop)) & set(OBJECT_NUMBERS))
    )


def _list_of(prop: dict[str, Any]) -> bool:
    return "array" in _types(prop) or any(
        item.get("type") == "array" for item in prop.get("anyOf", [])
    )


def _reachable(doc: dict[str, Any], roots: list[dict[str, Any]]) -> set[str]:
    schemas = doc["components"]["schemas"]
    seen: set[str] = set()
    stack = [name for root in roots for name in _refs(root)]
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        for prop_name, prop in schemas[name].get("properties", {}).items():
            if prop_name != "provenance":
                stack.extend(_refs(prop))
    return seen


def _holds_number(doc: dict[str, Any], root: dict[str, Any]) -> bool:
    schemas = doc["components"]["schemas"]
    if _types(root) & {"number", "integer"}:
        return True
    for name in _reachable(doc, [root]) | set(_refs(root)):
        if name in OBJECT_NUMBERS:
            return True
        for prop_name, prop in schemas[name].get("properties", {}).items():
            if prop_name != "provenance" and _numeric(prop):
                return True
    return False


def _scope_schemas(doc: dict[str, Any]) -> set[str]:
    roots = [
        s
        for op_id, op in _operations(doc)
        if op_id in SCOPE_OPERATIONS
        for s in _response_schemas(op)
    ]
    return _reachable(doc, roots)


def _declaration(prop: dict[str, Any]) -> dict[str, Any] | None:
    return prop.get("x-oddvex-number")


# ------------------------------------------------------------------- test 1
def test_every_in_scope_numeric_property_is_declared(doc: dict[str, Any]) -> None:
    schemas = doc["components"]["schemas"]
    problems: list[str] = []
    exempt_seen: dict[tuple[str, str], str] = {}
    declared = 0
    for name in sorted(_scope_schemas(doc)):
        for prop_name, prop in schemas[name].get("properties", {}).items():
            if prop_name == "provenance" or not _numeric(prop):
                continue
            where = f"{name}.{prop_name}"
            spec = _declaration(prop)
            if spec is None:
                problems.append(f"{where}: no x-oddvex-number")
                continue
            declared += 1
            kind = spec.get("kind")
            if kind in OBJECT_NUMBERS.values():
                if OBJECT_NUMBERS.get(name) != kind:
                    problems.append(f"{where}: {kind} outside its object")
                continue
            if name in OBJECT_NUMBERS:
                problems.append(f"{where}: a {name} member must be {OBJECT_NUMBERS[name]}")
            requested = spec.get("requested")
            if requested is not None and requested not in REQUEST_OPTIONS:
                problems.append(f"{where}: unknown request option {requested!r}")
            if kind in BOUND_KINDS:
                methods = spec.get("methods") or []
                if not methods:
                    problems.append(f"{where}: no methods")
                for method_id in methods:
                    if method_id not in registry.CURRENT:
                        problems.append(f"{where}: {method_id} is not registered")
                if spec.get("stored") and name not in STORED_CARRIERS:
                    problems.append(f"{where}: only {sorted(STORED_CARRIERS)} fields may be stored")
            elif kind in EXEMPT_KINDS:
                if not spec.get("reason"):
                    problems.append(f"{where}: an exemption needs a reason")
                if set(_refs(prop)) & set(OBJECT_NUMBERS):
                    problems.append(f"{where}: an object-valued number is never exempt")
                if "number" in _types(prop) and kind != "echo":
                    problems.append(f"{where}: a float may be exempt only as echo")
                exempt_seen[(name, prop_name)] = kind
            else:
                problems.append(f"{where}: unknown kind {kind!r}")
    assert problems == []
    assert exempt_seen == EXEMPT, "the exemption list is closed"
    assert declared > 100


# ------------------------------------------------------------------- test 2
def test_every_model_holding_numbers_declares_its_subject(doc: dict[str, Any]) -> None:
    schemas = doc["components"]["schemas"]
    scope = _scope_schemas(doc)

    def bound_here(name: str) -> bool:
        return any(
            (_declaration(p) or {}).get("kind") in BOUND_KINDS
            for n, p in schemas[name].get("properties", {}).items()
            if n != "provenance"
        )

    def bound_below(name: str, seen: frozenset[str] = frozenset()) -> bool:
        if name in seen:
            return False
        if bound_here(name):
            return True
        for prop_name, prop in schemas[name].get("properties", {}).items():
            if prop_name == "provenance":
                continue
            for ref in _refs(prop):
                if ref not in OBJECT_NUMBERS and bound_below(ref, seen | {name}):
                    return True
        return False

    needs = {name for name in scope if name not in OBJECT_NUMBERS and bound_here(name)}
    for name in scope:
        for prop_name, prop in schemas[name].get("properties", {}).items():
            if prop_name != "provenance" and _list_of(prop):
                needs |= {r for r in _refs(prop) if r not in OBJECT_NUMBERS and bound_below(r)}
    problems: list[str] = []
    for name in sorted(needs):
        schema = schemas[name]
        if "x-oddvex-subject" not in schema:
            problems.append(f"{name}: no x-oddvex-subject")
            continue
        paths = schema["x-oddvex-subject"]
        if not paths and not schema.get("x-oddvex-subject-reason"):
            problems.append(f"{name}: an empty subject list needs a reason")
        for path in paths:
            node = schema
            for part in path.split("."):
                prop = node.get("properties", {}).get(part)
                if prop is None:
                    problems.append(f"{name}: subject {path} does not exist")
                    break
                refs = list(_refs(prop))
                node = schemas[refs[0]] if refs and "type" not in prop else prop
            else:
                kinds = _types(node) | ({"string"} if "enum" in node else set())
                if not kinds & _SUBJECT_TYPES:
                    problems.append(f"{name}: subject {path} is not a label")
    assert problems == []
    assert len(needs) > 20


# ------------------------------------------------------------------- test 3
def _backlog_ids() -> set[str]:
    return set(re.findall(r"^\*\*((?:P\d\.\d+)|(?:F\d+)) ", BACKLOG.read_text(), re.MULTILINE))


def test_scope_is_a_partition(doc: dict[str, Any]) -> None:
    ids = _backlog_ids()
    assert {"P0.2", "F03", "F34"} <= ids
    bearing: set[str] = set()
    problems: list[str] = []
    for op_id, op in _operations(doc):
        holds = any(_holds_number(doc, schema) for schema in _response_schemas(op))
        if holds:
            bearing.add(op_id)
            if (op_id in SCOPE_OPERATIONS) == (op_id in OUTSIDE_OPERATIONS):
                problems.append(f"{op_id}: in neither or both tables")
        names = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query"}
        if ("provenance" in names) != (op_id in SCOPE_OPERATIONS):
            problems.append(f"{op_id}: declares the parameter iff it is in scope")
    for op_id, (item, reason) in OUTSIDE_OPERATIONS.items():
        if op_id not in bearing:
            problems.append(f"{op_id}: listed outside but returns no number")
        if item != "none" and item not in ids:
            problems.append(f"{op_id}: {item} is not a backlog id")
        if item == "P0.2":
            problems.append(f"{op_id}: left outside for this item")
        if not reason:
            problems.append(f"{op_id}: no reason")
    assert problems == []
    # The count is derived, not written down: every operation that declares the parameter,
    # and only those, is in scope (21 from P0.2 plus those feature items added).
    declaring = {
        op_id
        for op_id, op in _operations(doc)
        if any(
            p.get("in") == "query" and p["name"] == "provenance" for p in op.get("parameters", [])
        )
    }
    assert len(SCOPE_OPERATIONS) == len(declaring) and declaring == SCOPE_OPERATIONS
    # And the exact count for this chain, so an operation that dropped the parameter and
    # left the scope together fails here, and the next item that changes the scope must
    # update it: 21 from P0.2; F01, check_bet_slip; F03, get_leak_report,
    # get_leak_report_breakdown and P0.1's get_bet_placement_prices (made a carrier by F03);
    # F05, get_tax_year_report; F12, get_scorecard_series and list_scorecard_records; F14,
    # propose_onboarding; F15, get_bet_tag_results.
    assert len(SCOPE_OPERATIONS) == 30
    assert bearing >= SCOPE_OPERATIONS


# ------------------------------------------------------------------- test 4
def test_carriers_cover_every_bound_leaf(doc: dict[str, Any]) -> None:
    """Walking from each in-scope response, every bound number lies under a carrier (a
    schema with a ``provenance`` property), and every carrier reachable from scope has at
    least one bound path of its own."""
    schemas = doc["components"]["schemas"]
    problems: list[str] = []
    carriers: set[str] = set()

    def walk(name: str, carrier: str | None, seen: frozenset[str]) -> None:
        if name in seen or name in OBJECT_NUMBERS:
            return
        schema = schemas[name]
        if "provenance" in schema.get("properties", {}):
            carrier = name
            carriers.add(name)
        for prop_name, prop in schema.get("properties", {}).items():
            if prop_name == "provenance":
                continue
            spec = _declaration(prop) or {}
            if spec.get("kind") in BOUND_KINDS and carrier is None:
                problems.append(f"{name}.{prop_name}: bound but under no carrier")
            for ref in _refs(prop):
                walk(ref, carrier, seen | {name})

    for op_id, op in _operations(doc):
        if op_id in SCOPE_OPERATIONS:
            for schema in _response_schemas(op):
                for ref in _refs(schema):
                    walk(ref, None, frozenset())
    assert problems == []
    models = _carrier_models()
    for name in carriers:
        assert name in models, name
        assert any(b.role == "number" for b in bound_paths(models[name])), name
        # Every option only adds bound paths (F06): what is bound without it stays bound.
        plain = set(bound_paths(models[name]))
        assert plain <= set(bound_paths(models[name], REQUEST_OPTIONS)), name
    assert len(carriers) >= 15


def _carrier_models() -> dict[str, Any]:
    from pydantic import BaseModel

    from oddvex_api.api import quant_routes, schemas
    from oddvex_api.archive import schemas as archive_schemas
    from oddvex_api.bets import schemas as bet_schemas
    from oddvex_api.bettags import schemas as bet_tag_schemas
    from oddvex_api.checkbet import schemas as checkbet_schemas
    from oddvex_api.leak import schemas as leak_schemas
    from oddvex_api.onboarding import schemas as onboarding_schemas
    from oddvex_api.records import schemas as records_schemas
    from oddvex_api.scorecards import schemas as scorecard_schemas

    found: dict[str, Any] = {}
    modules = (
        schemas,
        bet_schemas,
        quant_routes,
        checkbet_schemas,
        archive_schemas,
        leak_schemas,
        records_schemas,
        scorecard_schemas,
        onboarding_schemas,
        bet_tag_schemas,
    )
    for module in modules:
        for value in vars(module).values():
            if (
                isinstance(value, type)
                and issubclass(value, BaseModel)
                and "provenance" in value.model_fields
            ):
                found[value.__name__] = value
    return found
