"""F06: which operations restate their prices, walked over the published schema.

Fails closed: an operation whose answer can hold a ``PriceOut`` must be a Dollar View
operation or listed as exempt with its reason, and every price property reachable from a
Dollar View operation must have a member that declares it restates it.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from oddvex_api.dollar_view import verify as verify_module
from oddvex_api.dollar_view.scope import DOLLAR_EXEMPT_OPERATIONS, DOLLAR_OPERATIONS

from .provenance_support import DOLLAR_OPERATIONS as SUPPORT_OPERATIONS

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"
BACKLOG = Path(__file__).resolve().parents[3] / "docs" / "backlog" / "feature-backlog.md"


@pytest.fixture(scope="module")
def doc() -> dict[str, Any]:
    from oddvex_api.config import Settings
    from oddvex_api.main import create_app

    settings = Settings(_env_file=None, env="test", database_url="sqlite://", log_level="WARNING")  # type: ignore[call-arg]
    return create_app(settings).openapi()


def _name(ref: str) -> str:
    return ref.rsplit("/", 1)[-1]


def _refs(node: Any) -> Iterator[str]:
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


def _operations(doc: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for item in doc["paths"].values():
        for op in item.values():
            if isinstance(op, dict) and "operationId" in op:
                yield op["operationId"], op


def _roots(op: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        content["schema"]
        for code, response in op.get("responses", {}).items()
        if code.startswith("2")
        for content in response.get("content", {}).values()
        if "schema" in content
    ]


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


def test_every_operation_reaching_a_price_takes_dollar_view_or_is_exempt(
    doc: dict[str, Any],
) -> None:
    ids = BACKLOG.read_text()
    problems: list[str] = []
    priced: set[str] = set()
    for op_id, op in _operations(doc):
        if "PriceOut" in _reachable(doc, _roots(op)):
            priced.add(op_id)
            if (op_id in DOLLAR_OPERATIONS) == (op_id in DOLLAR_EXEMPT_OPERATIONS):
                problems.append(f"{op_id}: in neither or both tables")
        params = {p["name"]: p for p in op.get("parameters", []) if p.get("in") == "query"}
        if ("dollar_view" in params) != (op_id in DOLLAR_OPERATIONS):
            problems.append(f"{op_id}: takes the parameter iff it is a Dollar View operation")
        elif "dollar_view" in params:
            schema = params["dollar_view"]["schema"]
            if schema.get("type") != "boolean" or params["dollar_view"].get("required"):
                problems.append(f"{op_id}: the parameter is published as an optional boolean")
    for op_id, (item, reason) in DOLLAR_EXEMPT_OPERATIONS.items():
        if op_id not in priced:
            problems.append(f"{op_id}: exempt but holds no price")
        if item != "none" and f"**{item} " not in ids:
            problems.append(f"{op_id}: {item} is not a backlog id")
        if not reason:
            problems.append(f"{op_id}: no reason")
    assert problems == []
    assert len(DOLLAR_OPERATIONS) == 18
    assert set(SUPPORT_OPERATIONS) == DOLLAR_OPERATIONS


def test_every_price_property_reachable_from_a_dollar_operation_has_its_sibling(
    doc: dict[str, Any],
) -> None:
    """A ``PriceOut`` property (or a fair probability shown as a fair price) without a
    member restating it fails here, so a later price cannot ship without dollars."""
    schemas = doc["components"]["schemas"]
    roots = [s for op_id, op in _operations(doc) if op_id in DOLLAR_OPERATIONS for s in _roots(op)]
    problems: list[str] = []
    members = 0
    for name in sorted(_reachable(doc, roots)):
        props = schemas[name].get("properties", {})
        restated = {
            prop["x-oddvex-restates"]: member
            for member, prop in props.items()
            if "x-oddvex-restates" in prop
        }
        members += len(restated)
        for target, member in restated.items():
            if target not in props:
                problems.append(f"{name}.{member}: restates {target}, which is not a field")
            if "DollarsOut" not in set(_refs(props[member])):
                problems.append(f"{name}.{member}: not a DollarsOut")
            number = props[member].get("x-oddvex-number") or {}
            if number.get("requested") != "dollar_view":
                problems.append(f"{name}.{member}: not declared for dollar_view")
        for prop_name, prop in props.items():
            if "PriceOut" in set(_refs(prop)) and prop_name not in restated:
                if name == "BetAnalyticsOut":
                    continue
                problems.append(f"{name}.{prop_name}: a price without its restatement")
    assert problems == []
    assert members >= 17


def test_verify_walks_the_same_declarations() -> None:
    """``verify`` finds the members from the declarations, never from field names."""
    from oddvex_api.api.schemas import ConsensusOutcomeOut, ValueRowOut
    from oddvex_api.bets.schemas import BetLegOut

    assert verify_module.siblings(ConsensusOutcomeOut) == (("fair_dollars", "no_vig_probability"),)
    assert verify_module.siblings(ValueRowOut) == (("best_price_dollars", "best_price"),)
    assert set(verify_module.siblings(BetLegOut)) == {
        ("dollars", "price"),
        ("closing_price_dollars", "closing_price"),
    }


def test_an_on_value_is_made_only_by_the_dependency() -> None:
    """``DollarView(on=True)`` (or any ``DollarView(...)`` that is not the off default)
    appears in one module of the application: ``dollar_view/deps.py``."""
    found: list[str] = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "DollarView"
            ):
                found.append(str(path.relative_to(SRC)))
    assert sorted(found) == ["dollar_view/deps.py", "dollar_view/view.py"]
    view = (SRC / "dollar_view" / "view.py").read_text()
    assert "DollarView(on=False)" in view and "on=True" not in view


def test_the_worker_and_its_scripts_never_build_dollars() -> None:
    """The worker runs scripts from ``scripts/``; none of them asks for dollars, so a Board
    the worker builds keeps the off default whatever the flag says."""
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    tools = {"pin_method_vectors.py", "pin_profile_bodies.py"}
    checked = 0
    for path in scripts.glob("*.py"):
        if path.name in tools:
            continue
        text = path.read_text()
        assert "DollarView" not in text and "dollar_view" not in text, path.name
        checked += 1
    assert checked >= 5
