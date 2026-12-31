"""Bet tags (F15) and the data rights: the account export carries the tags, links and
rules; deleting a bet, a tag or an account leaves nothing behind."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from oddvex_api.bettags import export as tag_export
from oddvex_api.db import Bet, BetTag, BetTagLink, BetTagRule, User

from .bet_tags_support import account, make_tags_app, set_flags
from .test_bet_tags_api import BET


@pytest.fixture
def client(make_settings: Any) -> Any:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True)
        yield client


def _populate(acct: Any, bets: int = 3) -> dict[str, Any]:
    ids = [acct.create_bet(BET)["id"] for _ in range(bets)]
    model, boost = acct.create_tag("Own model"), acct.create_tag("Boost")
    for bet_id in ids:
        acct.set_tags(bet_id, [model["id"], boost["id"]])
    rule = acct.call(
        "POST",
        "/v1/bet-tags/rules",
        201,
        json={"tag_id": boost["id"], "conditions": {"sport": "x"}},
    )
    return {"bets": ids, "tags": [model["id"], boost["id"]], "rule": rule["rule"]["id"]}


def _counts(client: TestClient) -> dict[str, int]:
    """Rows per table, and rows whose user, bet or tag is gone (orphans)."""
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        users = select(User.id)
        return {
            "tags": db.scalar(select(func.count()).select_from(BetTag)) or 0,
            "links": db.scalar(select(func.count()).select_from(BetTagLink)) or 0,
            "rules": db.scalar(select(func.count()).select_from(BetTagRule)) or 0,
            "orphans": sum(
                db.scalar(select(func.count()).select_from(model).where(clause)) or 0
                for model, clause in (
                    (BetTag, BetTag.user_id.not_in(users)),
                    (BetTagRule, BetTagRule.tag_id.not_in(select(BetTag.id))),
                    (BetTagLink, BetTagLink.tag_id.not_in(select(BetTag.id))),
                    (BetTagLink, BetTagLink.bet_id.not_in(select(Bet.id))),
                    (BetTagLink, BetTagLink.user_id.not_in(users)),
                )
            ),
        }


def test_export_carries_tags_rules_and_links(client: TestClient, monkeypatch: Any) -> None:
    acct = account(client)
    held = _populate(acct)
    monkeypatch.setattr(tag_export, "BATCH", 4)  # 6 links: two batches
    body = client.get("/v1/me/export", headers=acct.headers).json()
    assert [t["name"] for t in body["bet_tags"]] == ["Boost", "Own model"]
    boost = body["bet_tags"][0]
    assert [r["id"] for r in boost["rules"]] == [held["rule"]]
    assert boost["rules"][0]["conditions"] == {"sport": "x"}
    links = {(link["bet_id"], link["tag_id"], link["via"]) for link in body["bet_tag_links"]}
    assert links == {(b, t, "hand") for b in held["bets"] for t in held["tags"]}
    assert len(body["bet_tag_links"]) == 6
    assert list(body)[-2:] == ["bet_tags", "bet_tag_links"]
    # Another account's export holds none of it; without tags both members are null.
    other = account(client, "grace@example.test")
    other_body = client.get("/v1/me/export", headers=other.headers).json()
    assert other_body["bet_tags"] is None and other_body["bet_tag_links"] is None


def test_deletes_cascade(client: TestClient) -> None:
    acct = account(client)
    held = _populate(acct)
    keep = account(client, "grace@example.test")
    _populate(keep, bets=1)
    assert _counts(client) == {"tags": 4, "links": 8, "rules": 2, "orphans": 0}
    acct.call("DELETE", f"/v1/bets/{held['bets'][0]}", 204)
    assert _counts(client) == {"tags": 4, "links": 6, "rules": 2, "orphans": 0}
    acct.call("DELETE", f"/v1/bet-tags/{held['tags'][1]}", 204)  # Boost and its rule
    assert _counts(client) == {"tags": 3, "links": 4, "rules": 1, "orphans": 0}
    assert client.delete("/v1/me", headers=acct.headers).status_code == 204
    assert _counts(client) == {"tags": 2, "links": 2, "rules": 1, "orphans": 0}
    assert len(keep.links()) == 1
