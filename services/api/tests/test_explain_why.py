"""F07: "Every card and alert has a 'why is this here' link": a reviewed static rule for
every value row and every notification kind, and the catalog route that serves them.

When F04's Today cards are merged, their keys (``today.<kind>[.<reason>]``) join
:data:`EXPECTED_SOURCES` here and their rules join ``explain/why.py``."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from oddvex_api.explain import why
from oddvex_api.notifications.schemas import NOTIFICATION_KINDS
from oddvex_api.notifications.service import week_start
from oddvex_api.quant.value import MIN_CONSENSUS_BOOKS

from .explain_support import explain_on

#: Every surface that shows a "why is this here" link: the one list of its keys.
EXPECTED_SOURCES: dict[str, set[str]] = {
    "value screen rows": {"value.row"},
    "notifications": {f"notification.{kind}" for kind in NOTIFICATION_KINDS},
}


def test_there_is_a_rule_for_every_card_and_notification_kind_and_no_other() -> None:
    expected = set().union(*EXPECTED_SOURCES.values())
    assert set(why.RULES) == expected


def test_the_rule_texts_agree_with_the_code_that_applies_them() -> None:
    """The figures a rule's text states are the ones the code uses."""
    value = " ".join(why.RULES["value.row"].summary)
    assert f"at least {MIN_CONSENSUS_BOOKS} other sportsbooks" in value
    # The staking reminder's week starts on Monday (UTC).
    assert week_start(datetime(2026, 3, 14, 19, 30, tzinfo=UTC)).weekday() == 0
    assert "since Monday (UTC)" in " ".join(why.RULES["notification.stake_reminder"].summary)


def test_the_catalog_route_serves_every_rule_sorted(client: TestClient) -> None:
    explain_on(client)
    response = client.get("/v1/explain/why")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "public, max-age=300"
    rules = response.json()["rules"]
    assert [rule["key"] for rule in rules] == sorted(why.RULES)
    first = why.RULES[rules[0]["key"]]
    assert rules[0] == {
        "key": rules[0]["key"],
        "version": first.version,
        "title": first.title,
        "summary": list(first.summary),
    }
