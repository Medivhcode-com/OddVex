"""Bet tags (F15): the tag routes, caps, names, ownership and the ``list_bets`` parameters."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from oddvex_api.bettags.limits import MAX_TAGS
from oddvex_api.db import BetTag
from oddvex_api.textnorm import fold

from .bet_tags_support import Account, account, make_tags_app, set_flags, set_plan
from .test_provenance_flag import _Statements

BET = {
    "legs": [
        {
            "selection": "Harbor City Tides ML",
            "market": "moneyline",
            "odds": "1.910000",
            "odds_format": "decimal",
        }
    ],
    "stake": 10,
    "sportsbook": "Northline (fictional)",
    "placed_at": "2026-02-01T12:00:00Z",
}
ZERO = "0" * 32


@pytest.fixture
def client(make_settings: Any) -> Any:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        yield client


def _on(client: TestClient, gating: bool = True) -> None:
    set_flags(client.app, bet_tags=True, premium_gating=gating)  # type: ignore[arg-type]


def test_every_route_is_404_while_the_flag_is_off(client: TestClient) -> None:
    acct = account(client)
    bet = acct.create_bet(BET)
    calls = [
        ("GET", "/v1/bet-tags", None),
        ("POST", "/v1/bet-tags", {"name": "Own model"}),
        ("PATCH", f"/v1/bet-tags/{ZERO}", {"name": "Own model"}),
        ("DELETE", f"/v1/bet-tags/{ZERO}", None),
        ("PUT", f"/v1/bets/{bet['id']}/tags", {"tag_ids": []}),
        ("GET", "/v1/bet-tags/rules", None),
        ("POST", "/v1/bet-tags/rules", {"tag_id": ZERO, "conditions": {"sport": "nba"}}),
        ("DELETE", f"/v1/bet-tags/rules/{ZERO}", None),
        ("POST", f"/v1/bet-tags/rules/{ZERO}/apply", None),
        ("GET", "/v1/bet-tags/results", None),
        ("GET", "/v1/bets/export-csv", None),
        ("POST", "/v1/bets/import-csv", {"csv": "bet_id\r\n", "first_row": 2}),
    ]
    for method, path, body in calls:
        response = client.request(method, path, headers=acct.headers, json=body)
        assert response.status_code == 404, (method, path, response.text)


#: Values of the two ``list_bets`` parameters, valid and invalid while the flag is on.
_OFF_PARAMS: tuple[dict[str, str], ...] = (
    {"include_tags": "maybe"},
    {"tag": "x" * 40},
    {"tag": "x" * 40, "include_tags": "maybe"},
    {"include_tags": ""},
    {"tag": ZERO},
    {"include_tags": "true"},
    {"tag": "", "include_tags": "false"},
)


def test_list_bets_parameters_are_ignored_while_off(client: TestClient) -> None:
    """Off is exactly the behaviour before F15: the parameters are unknown query values,
    whatever they hold (an unknown query value is never validated), and the request runs
    the same statements plus one flag read."""
    acct = account(client)
    acct.create_bet(BET)
    engine = client.app.state.engine  # type: ignore[attr-defined]

    def listed(params: dict[str, str] | None) -> tuple[Any, _Statements]:
        recorder = _Statements()
        event.listen(engine, "before_cursor_execute", recorder)
        try:
            response = client.get("/v1/bets", headers=acct.headers, params=params)
        finally:
            event.remove(engine, "before_cursor_execute", recorder)
        return response, recorder

    before, plain = listed(None)
    assert before.status_code == 200
    assert "tag_ids" not in before.json()[0]
    for params in _OFF_PARAMS:
        after, seen = listed(params)
        assert (after.status_code, after.content) == (before.status_code, before.content), params
        assert seen.flag_reads_by_key()["bet_tags"] == 1, params
        flag_free = [s for s in seen.seen if not ("feature_flags" in s and s.startswith("select"))]
        assert flag_free == [s for s in plain.seen if "feature_flags" not in s], params


def test_list_bets_parameters_are_checked_while_on(client: TestClient) -> None:
    """On, the two parameters are validated as declared: 422 ``validation_error`` with the
    parameter's location, as FastAPI answers for any other query value."""
    _on(client)
    acct = account(client)
    acct.create_bet(BET)
    for params, name in (
        ({"include_tags": "maybe"}, "include_tags"),
        ({"include_tags": ""}, "include_tags"),
        ({"tag": "x" * 33}, "tag"),
        ({"tag": ""}, "tag"),
    ):
        body = acct.call("GET", "/v1/bets", 422, params=params)
        assert body["error"]["code"] == "validation_error", params
        assert [d["loc"] for d in body["error"]["details"]] == [["query", name]], params
    # Every spelling of a boolean FastAPI takes still works.
    for value in ("1", "yes", "on", "TRUE"):
        assert "tag_ids" in acct.bets(include_tags=value)[0]
    for value in ("0", "no", "off", "False"):
        assert "tag_ids" not in acct.bets(include_tags=value)[0]
    acct.call("GET", "/v1/bets", 404, params={"tag": "x" * 32})


def test_list_bets_documents_both_parameters() -> None:
    """The OpenAPI document still describes both parameters as they are checked while on."""
    from oddvex_api.config import Settings
    from oddvex_api.main import create_app

    settings = Settings(_env_file=None, env="development", database_url="sqlite://")  # type: ignore[call-arg]
    schema = create_app(settings).openapi()
    params = {p["name"]: p for p in schema["paths"]["/v1/bets"]["get"]["parameters"]}
    assert params["tag"]["schema"]["anyOf"][0] == {
        "maxLength": 32,
        "minLength": 1,
        "type": "string",
    }
    assert params["include_tags"]["schema"]["type"] == "boolean"
    assert params["include_tags"]["in"] == params["tag"]["in"] == "query"


def test_tag_a_bet_filter_and_include_tags(client: TestClient) -> None:
    _on(client)
    acct = account(client)
    first, second = acct.create_bet(BET), acct.create_bet(BET)
    model = acct.create_tag("Own model")
    boost = acct.create_tag("Boost")
    assert acct.set_tags(first["id"], [model["id"], boost["id"]])["tag_ids"] == [
        boost["id"],
        model["id"],
    ]  # name order
    assert [b["id"] for b in acct.bets(tag=model["id"])] == [first["id"]]
    listed = {b["id"]: b for b in acct.bets(include_tags="true")}
    assert listed[first["id"]]["tag_ids"] == [boost["id"], model["id"]]
    assert listed[second["id"]]["tag_ids"] == []
    assert "tag_ids" not in acct.bets()[0]
    counts = {t["name"]: t["bet_count"] for t in acct.tags()}
    assert counts == {"Boost": 1, "Own model": 1}
    # Replacing the set removes what is not given.
    acct.set_tags(first["id"], [boost["id"]])
    assert acct.bets(tag=model["id"]) == []
    assert acct.links()[first["id"]] == {(boost["id"], "hand")}
    # An unknown tag in the filter is 404.
    acct.call("GET", "/v1/bets", 404, params={"tag": ZERO})


def test_names_are_cleaned_and_folded(client: TestClient) -> None:
    _on(client)
    acct = account(client)
    assert acct.create_tag("  Own model ")["name"] == "Own model"
    for taken in ("own MODEL", "\uff2f\uff57\uff4e model", "Own   model"):
        body = acct.create_tag(taken, status=409)
        assert body["error"]["code"] == "tag_name_taken"
    for name, reason in (
        ("   ", "empty"),
        ("x" * 41, "too_long"),
        ("Own\u0007model", "control_character"),
        ("Line\u2028break", "control_character"),
        ("ﷺ" * 15, "folded_too_long"),  # 15 characters; NFKC makes 270
    ):
        body = acct.create_tag(name, status=422)
        assert body["error"]["code"] == "invalid_tag_name"
        assert body["error"]["details"]["reason"] == reason, name
    assert len(fold("ﷺ" * 14)) <= 255
    acct.create_tag("ﷺ" * 14)
    # Accents are kept: a different tag.
    acct.create_tag("Créateur")
    acct.create_tag("Createur")


def test_rename_and_delete(client: TestClient) -> None:
    _on(client)
    acct = account(client)
    bet = acct.create_bet(BET)
    tag = acct.create_tag("Hunch")
    other = acct.create_tag("Boost")
    acct.set_tags(bet["id"], [tag["id"], other["id"]])
    renamed = acct.call("PATCH", f"/v1/bet-tags/{tag['id']}", json={"name": "Gut feel"})
    assert (renamed["name"], renamed["bet_count"]) == ("Gut feel", 1)
    acct.call("PATCH", f"/v1/bet-tags/{tag['id']}", 409, json={"name": "BOOST"})
    # Renaming to its own name in another case is allowed.
    acct.call("PATCH", f"/v1/bet-tags/{tag['id']}", json={"name": "GUT FEEL"})
    acct.call(
        "POST",
        "/v1/bet-tags/rules",
        201,
        json={"tag_id": tag["id"], "conditions": {"sport": "nba"}},
    )
    acct.call("DELETE", f"/v1/bet-tags/{tag['id']}", 204)
    assert acct.links() == {bet["id"]: {(other["id"], "hand")}}
    assert acct.call("GET", "/v1/bet-tags/rules") == []
    assert len(acct.bets()) == 1
    # Deleting the bet removes its links; the tag stays.
    acct.call("DELETE", f"/v1/bets/{bet['id']}", 204)
    assert acct.links() == {}
    assert [t["name"] for t in acct.tags()] == ["Boost"]


def test_caps_per_bet_and_per_account(client: TestClient) -> None:
    _on(client)
    acct = account(client)
    bet = acct.create_bet(BET)
    ids = [acct.create_tag(f"Tag {n}")["id"] for n in range(6)]
    body = acct.set_tags(bet["id"], ids, status=422)
    assert body["error"]["code"] == "too_many_tags"
    body = acct.set_tags(bet["id"], [ids[0], ids[0]], status=422)
    assert body["error"]["code"] == "repeated_tag"
    acct.set_tags(bet["id"], ids[:5])
    # The account cap: 100 tags, whatever the plan.
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user_id = acct.user_id()
        now = datetime(2026, 2, 1, tzinfo=UTC)
        for n in range(6, MAX_TAGS - 1):
            db.add(BetTag(user_id=user_id, name=f"Tag {n}", name_key=f"tag {n}", created_at=now))
        db.commit()
    acct.create_tag("The hundredth")
    assert len(acct.tags()) == MAX_TAGS
    body = acct.create_tag("One more", status=409)
    assert body["error"]["code"] == "tag_limit_reached"
    limits = acct.call("GET", "/v1/bet-tags")["limits"]
    assert (limits["tags_per_account"], limits["tags_per_bet"], limits["rules_per_account"]) == (
        100,
        5,
        20,
    )


def test_free_plan_has_three_tags_and_no_rules_or_results(client: TestClient) -> None:
    _on(client)
    acct = account(client, plan="free")
    for n in range(3):
        acct.create_tag(f"Tag {n}")
    body = acct.create_tag("Tag 3", status=403)
    assert body["error"]["code"] == "allowance_reached"
    assert body["error"]["details"]["limit"] == 3
    tag_id = acct.tag_id("Tag 0")
    acct.call(
        "POST", "/v1/bet-tags/rules", 403, json={"tag_id": tag_id, "conditions": {"sport": "nba"}}
    )
    acct.call("GET", "/v1/bet-tags/results", 403)
    # Tagging by hand and the CSV routes are free.
    bet = acct.create_bet(BET)
    acct.set_tags(bet["id"], [tag_id])
    assert acct.export_csv().count("\r\n") == 2
    # With premium_gating off nothing is enforced.
    _on(client, gating=False)
    acct.create_tag("Tag 3")
    acct.call("GET", "/v1/bet-tags/results")
    # A downgrade keeps every tag; only new ones are refused.
    _on(client)
    set_plan(client.app, acct.email, "free")  # type: ignore[arg-type]
    assert len(acct.tags()) == 4


def test_another_accounts_tags_and_bets_are_404(client: TestClient) -> None:
    _on(client)
    owner = account(client)
    bet = owner.create_bet(BET)
    tag = owner.create_tag("Own model")
    other: Account = account(client, "grace@example.test")
    mine = other.create_bet(BET)
    other.call("PATCH", f"/v1/bet-tags/{tag['id']}", 404, json={"name": "Mine"})
    other.call("DELETE", f"/v1/bet-tags/{tag['id']}", 404)
    other.set_tags(mine["id"], [tag["id"]], status=404)
    other.set_tags(bet["id"], [], status=404)
    other.call("GET", "/v1/bets", 404, params={"tag": tag["id"]})
    other.call(
        "POST",
        "/v1/bet-tags/rules",
        404,
        json={"tag_id": tag["id"], "conditions": {"sport": "nba"}},
    )
    assert other.tags() == []
    assert owner.links() == {}
