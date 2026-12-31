"""Bet tags (F15) and F02's reversible duplicate correction: undo restores the tags."""

from __future__ import annotations

from typing import Any

from .bet_tags_support import Account, set_flags, set_plan
from .sync_inbox_support import scenario_world


def _world(make_settings: Any) -> Any:
    return scenario_world(make_settings, "duplicate")


def test_duplicate_undo_restores_tags(make_settings: Any) -> None:
    for world in _world(make_settings):
        set_flags(world.app, bet_tags=True, premium_gating=True)
        set_plan(world.app, "ada@example.test", "premium")
        acct = Account(world.client, world.headers, "ada@example.test")
        copy = world.manual["hand-dup-copy"]
        hunch, boost, gone = (acct.create_tag(n)["id"] for n in ("Hunch", "Boost", "Gone"))
        acct.set_tags(copy, [hunch, gone])
        rule = acct.call(
            "POST",
            "/v1/bet-tags/rules",
            201,
            json={"tag_id": boost, "conditions": {"source": "manual"}},
        )
        assert rule["applied"]["linked"] >= 1
        before = acct.links()[copy]
        assert before == {(hunch, "hand"), (gone, "hand"), (boost, "rule")}
        (exception,) = world.inbox()["exceptions"]
        resolution = world.act(exception["id"], "correct")
        assert copy not in acct.links()
        acct.call("DELETE", f"/v1/bet-tags/{gone}", 204)  # deleted while the bet was away

        reverted = world.revert(resolution["id"])

        assert reverted["tags_restored"] == 2
        assert acct.links()[copy] == {(hunch, "hand"), (boost, "rule")}


def test_undo_without_tags_reports_nothing(make_settings: Any) -> None:
    for world in _world(make_settings):
        (exception,) = world.inbox()["exceptions"]
        resolution = world.act(exception["id"], "correct")
        reverted = world.revert(resolution["id"])
        assert "tags_restored" not in reverted
        assert "tags" not in resolution.get("change", {}).get("before", {})
