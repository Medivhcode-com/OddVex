"""F06 Dollar View, the "Done when" line: "the toggle persists in the profile and applies on
odds, value, prop, tracker and calculator screens".

Clause A is proved by two application instances that share only the database (P0.4's
``Sync`` arrangement). Clause B (``test_dollar_view_applies_to_every_price_...``) reads every
``DOLLAR_CASES`` answer: a walk driven by the published schema finds every price, and an
oracle written here with ``fractions.Fraction`` (independent of ``quant``) checks each
restatement. Synthetic provider, frozen clocks; nothing reads the wall clock or waits.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from fractions import Fraction
from math import floor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from oddvex_api.config import Settings
from oddvex_api.flags import service as flags
from oddvex_api.main import create_app

from .conftest import EXTERNAL_DATABASE_URL, AppFactory, _reset_external_database, register
from .profile_support import EMAIL, Sync, enable_profile, login
from .profile_support import sync as sync  # the fixture
from .provenance_support import (
    DOLLAR_CASES,
    DOLLAR_OPERATIONS,
    DOLLARS,
    FROZEN_NOW,
    LATER_NOW,
    Accounts,
    Case,
    build_tracker_accounts,
    case_clients,
    refs_of,
    response_schema,
    run_case,
    set_flag_on,
)

FLAG = "dollar_view"


def enable_dollar_view(app: Any, enabled: bool = True) -> None:
    with app.state.session_factory() as db:
        flags.set_flag(db, FLAG, enabled)
        db.commit()


# ------------------------------------------------------------------ clause A
def test_the_toggle_persists_in_the_profile_and_another_session_reads_it(
    sync: Sync, make_app: AppFactory
) -> None:
    enable_dollar_view(sync.a.app)
    before = sync.get("b")
    assert before["dollar_view"] is False

    answer = sync.patch("a", {"dollar_view": True})
    assert answer["dollar_view"] is True
    assert answer["version"] == before["version"] + 1
    # The other session, on the other instance, reads the stored row.
    assert sync.get("b") == answer
    # So does an instance created afterwards.
    with TestClient(make_app()) as third:
        later = third.get("/v1/me/profile", headers=login(third, EMAIL))
        assert later.status_code == 200 and later.json() == answer

    # Back the other way.
    off = sync.patch("b", {"dollar_view": False})
    assert off["dollar_view"] is False and off["version"] == answer["version"] + 1
    assert sync.get("a") == off


def test_the_toggle_is_absent_and_refused_as_an_unknown_key_while_the_flag_is_off(
    make_app: AppFactory,
) -> None:
    app = make_app()
    with TestClient(app) as client:
        account = register(client, EMAIL)
        enable_profile(app)
        headers = {"Authorization": f"Bearer {account['access_token']}"}
        document = client.get("/v1/me/profile", headers=headers).json()
        assert "dollar_view" not in document
        refused = client.patch("/v1/me/profile", json={"dollar_view": True}, headers=headers)
        assert refused.status_code == 422
        assert refused.json()["error"]["details"] == [
            {
                "loc": ["body", "dollar_view"],
                "message": "Extra inputs are not permitted",
                "type": "extra_forbidden",
            }
        ]


# ------------------------------------------------------------------ clause B
_CLOCKS = {"frozen": FROZEN_NOW, "later": LATER_NOW}
#: Restatements of the fair price itself (``d = 1/p``): won equals fair_won, cost is 0.
_FAIR_MEMBERS = {"fair_dollars", "fair_price_dollars"}


class Answered:
    def __init__(self) -> None:
        self.doc: dict[str, Any] = {}
        self.dollars: dict[str, Any] = {}
        self.plain: dict[str, Any] = {}
        self.accounts: Accounts | None = None
        self.stored_bets: dict[str, str] = {}
        self.stored_legs: dict[str, tuple[str, str | None]] = {}


def _app_factory(folder: Any) -> Any:
    counter = iter(range(100))

    def make(**overrides: Any) -> Any:
        provider = overrides.pop("provider")
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            env="test",
            database_url=EXTERNAL_DATABASE_URL or f"sqlite:///{folder}/d-{next(counter)}.db",
            rate_limit_enabled=False,
            log_level="WARNING",
            **overrides,
        )
        return create_app(settings, provider=provider)

    return make


def _six(value: Any) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.000001")))


@pytest.fixture(scope="module")
def answered(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Answered]:
    """Every ``DOLLAR_CASES`` request with the ``dollar_view`` flag on, sent with the
    parameter (the tracker accounts written with it), and the same requests without it."""
    if EXTERNAL_DATABASE_URL:
        _reset_external_database(EXTERNAL_DATABASE_URL)
    result = Answered()
    with case_clients(_app_factory(tmp_path_factory.mktemp("dollars"))) as clients:
        frozen = clients("frozen")
        for clock in ("frozen", "later"):
            set_flag_on(clients(clock), FLAG)
        accounts = build_tracker_accounts(frozen, DOLLARS, sync=False)
        result.accounts = accounts
        result.doc = frozen.app.openapi()  # type: ignore[attr-defined]
        for case in DOLLAR_CASES:
            if case.account == "sync":
                continue
            status, content = run_case(case, clients(case.clock), accounts, DOLLARS)
            assert status in (200, 201), (case.name, status, content[:300])
            result.dollars[case.name] = json.loads(content)
            if case.captured is None:
                status, content = run_case(case, clients(case.clock), accounts)
                assert status in (200, 201), (case.name, status)
                result.plain[case.name] = json.loads(content)
        from oddvex_api.db import Bet, BetLeg

        with frozen.app.state.session_factory() as db:  # type: ignore[attr-defined]
            for bet_id, odds in db.execute(select(Bet.id, Bet.odds_decimal)):
                result.stored_bets[bet_id] = _six(odds)
            for leg_id, odds, closing in db.execute(
                select(BetLeg.id, BetLeg.odds_decimal, BetLeg.closing_odds_decimal)
            ):
                result.stored_legs[leg_id] = (
                    _six(odds),
                    _six(closing) if closing is not None else None,
                )
    yield result


# ----------------------------------------------------- the oracle (no quant)
def _cents(amount: Fraction) -> float:
    """Half up, a tie away from zero, written here independently of ``quant``."""
    whole = floor(abs(amount) * 100 + Fraction(1, 2))
    return float(Fraction(-whole if amount < 0 else whole, 100)) if whole else 0.0


def _american(price: int) -> Fraction:
    return Fraction(100 + price, 100) if price > 0 else Fraction(100 - price, -price)


def _typed(value: Any, odds_format: str = "american") -> Fraction:
    text = str(value).strip().lstrip("+") if odds_format != "fractional" else str(value)
    if odds_format == "american":
        return _american(int(Decimal(text)))
    if odds_format == "decimal":
        return Fraction(Decimal(text))
    top, _, bottom = text.partition("/")
    return 1 + Fraction(Decimal(top)) / Fraction(Decimal(bottom or "1"))


def _restated_price(
    case: Case, answered: Answered, path: str, obj: dict[str, Any], member: str, restated: str
) -> Fraction:
    """The exact decimal price behind a restated price, from its source: the quoted
    American price, the request body, or the stored row."""
    body = case.body or {}
    if case.operation.startswith("quant_"):
        if case.operation == "quant_parlay":
            legs = body["legs"]
            if member == "combined_price_dollars":
                product = Fraction(1)
                for leg in legs:
                    if leg.get("result", "pending") not in ("push", "void"):
                        product *= _typed(leg["odds"], leg.get("odds_format", "american"))
                return product
            leg = legs[int(path.split("[")[1].split("]")[0])]
            return _typed(leg["odds"], leg.get("odds_format", "american"))
        fmt = body.get("odds_format", "american")
        if case.operation == "quant_no_vig":
            return _typed(body["odds"][int(path.split("[")[1].split("]")[0])], fmt)
        if member == "closing_price_dollars":
            return _typed(body["closing_odds"], fmt)
        return _typed(body["odds"], fmt)
    if case.tracker:
        if member == "combined_price_dollars":
            return Fraction(Decimal(answered.stored_bets[obj["id"]]))
        odds, closing = answered.stored_legs[obj["id"]]
        text = closing if member == "closing_price_dollars" else odds
        assert text is not None
        return Fraction(Decimal(text))
    return _american(obj[restated]["american"])


def _printed_probability(
    case: Case, root: Any, obj: dict[str, Any], member: str
) -> tuple[float | None, int | None]:
    """The fair probability (and book count) the answer prints beside a restatement, where
    it prints one."""
    op = case.operation
    if op == "get_event_odds" and member == "dollars":
        key = obj.get("key") or obj.get("outcome_key")
        for outcome in root["consensus"]["outcomes"]:
            if outcome["key"] == key:
                return outcome["no_vig_probability"], root["consensus"]["books_used"]
    if member == "fair_dollars":
        return obj["no_vig_probability"], None
    if op == "list_value" and member == "best_price_dollars":
        return obj["consensus_probability"], obj["books_in_consensus"]
    if op == "quant_no_vig":
        return obj["no_vig_probability"], None
    if op == "quant_ev":
        return root["win_probability"], None
    if op == "quant_clv":
        return root["closing_no_vig_probability"], None
    if op == "quant_parlay":
        if member == "combined_price_dollars":
            return root["combined_probability"], None
        index = root["legs"].index(obj)
        return (case.body or {})["legs"][index].get("win_probability"), None
    return None, None


def _index(path: str) -> int:
    return int(path.rsplit("[", 1)[1].split("]")[0])


def _exact_fair(case: Case, root: Any, path: str, member: str, p: float) -> tuple[Fraction, bool]:
    """The exact fair probability behind a restatement, worked out here from what the user
    entered, and whether it is exact (``False``: the server reaches the same value through
    binary floating point, so it may differ in the 16th digit). A calculator's derived
    probability is never the printed 6-place figure: the no-vig and CLV probabilities are
    the multiplicative no-vig of the prices entered, a parlay's the product of the
    probabilities entered for its counted legs. On the board screens the consensus as
    printed is the fair price."""
    body = case.body or {}
    op = case.operation
    if op == "quant_no_vig":
        fmt = body.get("odds_format", "american")
        implied = [1 / _typed(value, fmt) for value in body["odds"]]
        return implied[_index(path)] / sum(implied), False
    if op == "quant_clv":
        fmt = body.get("odds_format", "american")
        closing = 1 / _typed(body["closing_odds"], fmt)
        opposite = 1 / _typed(body["closing_opposite_odds"], fmt)
        return closing / (closing + opposite), False
    if op == "quant_parlay" and member == "combined_price_dollars":
        joint = Fraction(1)
        for leg in body["legs"]:
            if leg.get("result", "pending") not in ("push", "void"):
                joint *= Fraction(repr(leg["win_probability"]))
        return joint, True
    return Fraction(repr(p)), True


def _rounded(amount: float | None, exact: Fraction, strict: bool) -> bool:
    """``amount`` is ``exact`` rounded half up to the cent; when ``strict`` is false, either
    neighbour of a value within 1e-9 of a half cent is accepted (binary floating point)."""
    if amount is None:
        return False
    if strict:
        return amount == _cents(exact)
    return abs(Fraction(repr(amount)) - exact) <= Fraction(1, 200) + Fraction(1, 10**9)


def _restatements(
    doc: dict[str, Any], operation: str, body: Any
) -> Iterator[tuple[str, dict[str, Any], str, str]]:
    """``(path, object, member, restated field)`` of every Dollar View member the schema
    of ``operation`` declares, walking ``body`` against it."""
    schemas = doc["components"]["schemas"]

    def walk(value: Any, node: dict[str, Any], where: str) -> Iterator[Any]:
        if isinstance(value, list):
            items = node.get("items")
            if items is None:
                for option in node.get("anyOf", []):
                    if option.get("type") == "array":
                        items = option["items"]
            for index, item in enumerate(value):
                yield from walk(item, items or {}, f"{where}[{index}]")
            return
        if not isinstance(value, dict):
            return
        names = refs_of(node)
        if not names:
            return
        for prop_name, prop in schemas[names[0]].get("properties", {}).items():
            if prop_name == "provenance":
                continue
            restates = prop.get("x-oddvex-restates")
            if restates is not None:
                yield where, value, prop_name, restates
            elif prop_name in value:
                yield from walk(value[prop_name], prop, f"{where}.{prop_name}")

    yield from walk(body, response_schema(doc, operation), "")


def test_dollar_view_applies_to_every_price_of_every_listed_operation(
    answered: Answered,
) -> None:
    problems: list[str] = []
    checked: dict[str, int] = {}
    costs = 0
    for case in DOLLAR_CASES:
        if case.name not in answered.dollars:
            continue
        root = answered.dollars[case.name]
        clock = _CLOCKS[case.clock].isoformat().replace("+00:00", "Z")
        count = 0
        for path, obj, member, restated in _restatements(answered.doc, case.operation, root):
            where = f"{case.name} {path}.{member}"
            if obj.get(restated) is None:
                if member in obj:
                    problems.append(f"{where}: a restatement without a price")
                continue
            dollars = obj.get(member)
            if dollars is None:
                problems.append(f"{where}: missing")
                continue
            count += 1
            if dollars["risked"] != 100.0:
                problems.append(f"{where}: risked")
            p = dollars["fair_probability"]
            if member in _FAIR_MEMBERS:
                if dollars["cannot_price"] is None:
                    exact, strict = _exact_fair(case, root, path, member, p)
                    fair = 100 * (1 / exact - 1)
                    if not (
                        _rounded(dollars["won"], fair, strict)
                        and dollars["fair_won"] == dollars["won"]
                        and dollars["cost"] == 0.0
                    ):
                        problems.append(f"{where}: fair price {dollars['won']} for {fair}")
                    if p != obj["no_vig_probability"]:
                        problems.append(f"{where}: not the printed probability")
                    # The fair price beside it, as the answer prints it (decimal, 4 places):
                    # its dollars restate that price, to the cent.
                    shown = obj[restated]
                    if isinstance(shown, dict) and "decimal" in shown:
                        beside = 100 * (Fraction(repr(shown["decimal"])) - 1)
                        if abs(Fraction(repr(dollars["won"])) - beside) > Fraction(101, 10000):
                            problems.append(
                                f"{where}: won {dollars['won']} is not the fair price "
                                f"{shown['decimal']} beside it"
                            )
                continue
            d = _restated_price(case, answered, path, obj, member, restated)
            if dollars["won"] != _cents(100 * (d - 1)):
                problems.append(f"{where}: won {dollars['won']} for {d}")
            if dollars["cost"] is None:
                if dollars["cannot_price"] is None or dollars["fair_won"] is not None:
                    problems.append(f"{where}: no cost and no reason")
                continue
            costs += 1
            exact, strict = _exact_fair(case, root, path, member, p)
            if not 0 < exact < 1 or dollars["cannot_price"] is not None:
                problems.append(f"{where}: priced against {p}")
                continue
            if not _rounded(dollars["cost"], 100 * (1 - exact * d), strict):
                problems.append(f"{where}: cost {dollars['cost']}")
            if not _rounded(dollars["fair_won"], 100 * (1 / exact - 1), strict):
                problems.append(f"{where}: fair_won")
            printed, books = _printed_probability(case, root, obj, member)
            if printed is not None and printed != p:
                problems.append(f"{where}: {p} is not the printed {printed}")
            if dollars["fair_basis"] == "consensus":
                if dollars["fair_books"] < 2 or (
                    books is not None and books != dollars["fair_books"]
                ):
                    problems.append(f"{where}: books {dollars['fair_books']}")
                if dollars["fair_as_of"] != clock:
                    problems.append(f"{where}: as of {dollars['fair_as_of']}")
        checked[case.name] = count
    assert problems == []
    # Every listed operation has a case, and every case restates something.
    covered = {c.operation for c in DOLLAR_CASES if checked.get(c.name)}
    assert covered == set(DOLLAR_OPERATIONS)
    # A case with nothing restated has no price at all (a finished event's answer).
    for name, count in checked.items():
        if not count:
            assert '"american"' not in json.dumps(answered.dollars[name]), name
    assert sum(1 for count in checked.values() if count) >= len(checked) - 2
    assert costs > 500


def test_the_same_requests_without_the_parameter_carry_no_dollars(answered: Answered) -> None:
    def keys(value: Any) -> Iterator[str]:
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from keys(item)
        elif isinstance(value, list):
            for item in value:
                yield from keys(item)

    assert answered.plain
    for name, body in answered.plain.items():
        assert not [k for k in keys(body) if k.endswith("dollars")], name
        if '"american"' in json.dumps(body):
            assert answered.dollars[name] != body, name


def _objects(value: Any) -> Iterator[Any]:
    """Every object and list in an answer, depth first."""
    yield value
    if isinstance(value, dict):
        for item in value.values():
            yield from _objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from _objects(item)


def test_the_consensus_behind_props_and_the_games_list_is_worked_out_independently(
    answered: Answered,
) -> None:
    """Where an answer prints no consensus probability beside the amounts (prop offers, the
    games list's best moneyline), the oracle works it out: a prop's is the mean
    multiplicative no-vig over and under probability (6 places) of the compared offers
    that price both sides, from their American prices here; the best moneyline's sides
    are one consensus, so their fair probabilities sum to 1 (within the 6-place
    rounding). Review round 1 swapped the over and under probabilities, and pointed every
    moneyline side at the home probability, and the clause B test above still passed."""
    problems: list[str] = []
    props = moneylines = 0
    for name, root in answered.dollars.items():
        for value in _objects(root):
            if isinstance(value, list) and value and isinstance(value[0], dict):
                if "over_dollars" not in value[0]:
                    continue
                both = [
                    o
                    for o in value
                    if o.get("over") and o.get("under") and o.get("over_dollars")
                    if o["over_dollars"]["cannot_price"] != "not_compared"
                ]
                priced = [
                    (o, side)
                    for o in value
                    for side in ("over", "under")
                    if (o.get(f"{side}_dollars") or {}).get("fair_probability") is not None
                ]
                if not priced:
                    continue
                props += 1
                shares: dict[str, Fraction] = {"over": Fraction(0), "under": Fraction(0)}
                for offer in both:
                    over = 1 / _american(offer["over"]["american"])
                    under = 1 / _american(offer["under"]["american"])
                    shares["over"] += over / (over + under)
                    shares["under"] += under / (over + under)
                for offer, side in priced:
                    got = offer[f"{side}_dollars"]
                    expected = shares[side] / len(both)
                    if abs(Fraction(repr(got["fair_probability"])) - expected) > Fraction(
                        51, 10**8
                    ):
                        problems.append(f"{name} {side}: {got['fair_probability']} for {expected}")
                    if got["fair_books"] != len(both):
                        problems.append(f"{name} {side}: books {got['fair_books']}")
            elif isinstance(value, dict) and "best_moneyline" in value:
                sides = [s for s in (value["best_moneyline"] or {}).values() if s is not None]
                found = [(s.get("dollars") or {}).get("fair_probability") for s in sides]
                if len(found) < 2 or None in found:
                    continue
                moneylines += 1
                total = sum(Fraction(repr(p)) for p in found)
                if abs(total - 1) > Fraction(len(found), 2 * 10**6):
                    problems.append(f"{name} {value.get('id')}: best moneyline sums to {total}")
    assert problems == []
    assert props >= 3 and moneylines >= 20, (props, moneylines)
