"""Bet tags (F15): bulk rules, their conditions, caps and the provider key ``csv``."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from oddvex_api.bettags.limits import MAX_RULES
from oddvex_api.bettags.service import add_links
from oddvex_api.sync import MockSyncProvider, SyncRegistry

from .bet_tags_support import TagsSyncProvider, account, make_tags_app, set_flags
from .test_bet_tags_api import BET


@pytest.fixture
def acct(make_settings: Any) -> Any:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True, premium_gating=True)
        yield account(client)


def _rule(acct: Any, tag_id: str, conditions: Any, status: int = 201, **extra: Any) -> Any:
    body = {"tag_id": tag_id, "conditions": conditions, **extra}
    return acct.call("POST", "/v1/bet-tags/rules", status, json=body)


def test_conditions_are_checked(acct: Any) -> None:
    tag = acct.create_tag("Summit")["id"]
    assert _rule(acct, tag, {}, 422)["error"]["code"] == "invalid_rule"
    assert _rule(acct, tag, {"sport": "   "}, 422)["error"]["code"] == "invalid_rule"
    assert _rule(acct, tag, {"sport": "nba\u0007"}, 422)["error"]["code"] == "invalid_rule"
    # Unknown keys and values outside the lists are refused by the request model.
    assert _rule(acct, tag, {"league": "nba"}, 422)["error"]["code"] == "validation_error"
    assert _rule(acct, tag, {"bet_type": "teaser"}, 422)["error"]["code"] == "validation_error"
    assert _rule(acct, tag, {"sport": "x" * 33}, 422)["error"]["code"] == "validation_error"
    created = _rule(acct, tag, {"sportsbook": "Summit (fictional)", "source": "manual"})
    given = {k: v for k, v in created["rule"]["conditions"].items() if v is not None}
    assert given == {"sportsbook": "Summit (fictional)", "source": "manual"}
    assert acct.call("GET", "/v1/bet-tags/rules")[0]["id"] == created["rule"]["id"]


def test_duplicate_rules_compare_folded(acct: Any) -> None:
    tag = acct.create_tag("Summit")["id"]
    other = acct.create_tag("Other")["id"]
    _rule(acct, tag, {"sportsbook": "Summit (fictional)", "bet_type": "parlay"})
    for same in (
        {"sportsbook": "SUMMIT (fictional)", "bet_type": "parlay"},
        {"bet_type": "parlay", "sportsbook": "\uff33\uff55\uff4d\uff4d\uff49\uff54  (fictional)"},
    ):
        assert _rule(acct, tag, same, 409)["error"]["code"] == "rule_exists"
    # The same conditions for another tag, or other conditions, are new rules.
    _rule(acct, other, {"sportsbook": "Summit (fictional)", "bet_type": "parlay"})
    _rule(acct, tag, {"sportsbook": "Summit (fictional)"})


def test_rule_cap(acct: Any) -> None:
    tag = acct.create_tag("Many")["id"]
    for n in range(MAX_RULES):
        _rule(acct, tag, {"market": f"market {n}"}, apply_to_existing=False)
    body = _rule(acct, tag, {"market": "one more"}, 409)
    assert body["error"]["code"] == "rule_limit_reached"
    acct.call(
        "DELETE", f"/v1/bet-tags/rules/{acct.call('GET', '/v1/bet-tags/rules')[0]['id']}", 204
    )
    _rule(acct, tag, {"market": "one more"})


def test_a_full_bet_is_skipped_and_a_deleted_bet_is_harmless(acct: Any) -> None:
    bet = acct.create_bet(BET)
    ids = [acct.create_tag(f"Tag {n}")["id"] for n in range(6)]
    acct.set_tags(bet["id"], ids[:5])
    applied = _rule(acct, ids[5], {"sportsbook": "northline (fictional)"})["applied"]
    assert (applied["matched"], applied["linked"], applied["skipped_full"]) == (1, 0, 1)
    # add_links drops a pair whose bet is gone (deleted between the match and the insert).
    acct.call("DELETE", f"/v1/bets/{bet['id']}", 204)
    with acct.app.state.session_factory() as db:
        tally = add_links(
            db, acct.user_id(), [(bet["id"], ids[0])], "rule", datetime(2026, 2, 1, tzinfo=UTC)
        )
        db.commit()
    assert (tally.linked, tally.already, tally.skipped_full) == (0, 0, 0)


def test_rules_of_another_account_are_404(make_settings: Any) -> None:
    app = make_tags_app(make_settings)
    with TestClient(app) as client:
        set_flags(app, bet_tags=True)
        owner = account(client)
        rule = _rule(owner, owner.create_tag("Mine")["id"], {"sport": "nba"})["rule"]
        other = account(client, "grace@example.test")
        other.call("POST", f"/v1/bet-tags/rules/{rule['id']}/apply", 404)
        other.call("DELETE", f"/v1/bet-tags/rules/{rule['id']}", 404)
        assert other.call("GET", "/v1/bet-tags/rules") == []


def test_the_provider_key_csv_is_reserved() -> None:
    class CsvNamed(TagsSyncProvider):
        info = dataclasses.replace(TagsSyncProvider.info, key="csv")

    with pytest.raises(ValueError, match="csv"):
        SyncRegistry([MockSyncProvider(), CsvNamed([[]])])


class _Recorder:
    """A stand-in session that records each statement it is given and finds nothing."""

    def __init__(self) -> None:
        self.statements: list[Any] = []

    def _record(self, statement: Any, *_: Any, **__: Any) -> Any:
        self.statements.append(statement)
        return None

    def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._record(statement)

    def scalars(self, statement: Any, *args: Any, **kwargs: Any) -> list[Any]:
        self._record(statement)
        return []

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> list[Any]:
        self._record(statement)
        return []


def test_the_locks_serialize_writers_and_say_so() -> None:
    """Every row lock bet tags takes is ``FOR NO KEY UPDATE`` on PostgreSQL (exclusive
    between writers, so the allowance, cap and per-bet checks run one account writer at a
    time), and the code's own descriptions name that lock, not ``FOR KEY SHARE`` (which two
    writers can hold at once)."""
    from sqlalchemy.dialects import postgresql

    from oddvex_api.bettags import service
    from oddvex_api.errors import ApiError

    now = datetime(2026, 2, 1, tzinfo=UTC)
    db = _Recorder()
    service.lock_user(db, "u1")  # type: ignore[arg-type]
    service.add_links(db, "u1", [("b1", "t1")], "hand", now)  # type: ignore[arg-type]
    with pytest.raises(ApiError):
        service.set_bet_tags(db, "u1", "b1", [], now)  # type: ignore[arg-type]
    compiled = [str(s.compile(dialect=postgresql.dialect())) for s in db.statements]
    locking = [sql for sql in compiled if " FOR " in sql]
    assert len(locking) == 4  # lock_user, add_links' bets, set_bet_tags' user and bet
    assert all(sql.endswith("FOR NO KEY UPDATE") for sql in locking), locking
    source = Path(service.__file__).read_text()
    assert "KEY SHARE" not in source
    for described in (service.lock_user, service.add_links):
        assert "FOR NO KEY UPDATE" in (described.__doc__ or ""), described.__name__
