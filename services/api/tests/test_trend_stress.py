"""F10 Trend Stress Test: the "Done when" line, "the leave-one-out and overtime flags fire on
seeded logs for each league", and the guards around it.

Synthetic data only: the seeded logs of ``data/fixtures/trend_stress_logs.sample.json``
served by a :class:`ControlledProvider`, and ``SyntheticProvider(seed=20260101)``, both at
``FROZEN_NOW``. No test reads the wall clock or sleeps.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from oddvex_api import trend_stress as trend_module
from oddvex_api.auth.security import create_access_token
from oddvex_api.board import Board
from oddvex_api.config import Settings
from oddvex_api.db import User
from oddvex_api.deps import get_optional_user, optional_account
from oddvex_api.entitlements import catalog
from oddvex_api.entitlements.catalog import NOT_INCLUDED, Entitlement, Feature
from oddvex_api.errors import ApiError
from oddvex_api.flags.service import set_flag
from oddvex_api.provenance import codecs, registry
from oddvex_api.providers import ReplayProvider, SyntheticProvider
from oddvex_api.quant import props
from oddvex_api.quant.hitrate import hit_rate
from oddvex_api.suppression.withheld import NoCache

from .conftest import FROZEN_NOW, PASSWORD, AppFactory, SettingsFactory, register
from .fakes import ControlledProvider
from .provenance_support import BASELINE_CASES as _BASELINE_CASES
from .provenance_support import STATEMENTS_PATH, baseline_path, case_clients
from .replay_support import SHIFT_DAYS, replay_dataset, shifted
from .trend_support import (
    EXPECTED,
    LEAGUES,
    OUTPUT_PATHS,
    at_path,
    brute_force_loo,
    expected_verdict,
    seeded_entries,
    seeded_logs,
)

SRC = Path(__file__).resolve().parents[1] / "src" / "oddvex_api"
REPO = Path(__file__).resolve().parents[3]
SEED = 20260101
ON = {"trend_stress": "true"}


def _flag(app: Any, key: str, enabled: bool) -> None:
    with app.state.session_factory() as db:
        set_flag(db, key, enabled)
        db.commit()


@pytest.fixture
def world() -> ControlledProvider:
    return ControlledProvider()


@pytest.fixture
def seeded(make_app: AppFactory, world: ControlledProvider) -> Iterator[TestClient]:
    with TestClient(make_app(provider=world)) as client:
        _flag(client.app, "trend_stress", True)
        yield client


def _seeded_request(
    client: TestClient, world: ControlledProvider, league: str, request: str
) -> dict[str, Any]:
    entry = seeded_logs()[league]
    player, market = entry["log"]["playerId"], entry["market"]
    params, markers, _ = EXPECTED[request]
    world.set_prop_line(player, market, entry["line"])
    world.set_game_log(player, seeded_entries(league, FROZEN_NOW, markers=markers))
    client.app.state.cache.clear()  # type: ignore[attr-defined]
    response = client.get(f"/v1/players/{player}/props", params={"market": market, **params, **ON})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------------- "Done when"
@pytest.mark.parametrize("league", LEAGUES)
def test_flags_fire_on_seeded_logs_for_each_league(
    seeded: TestClient, world: ControlledProvider, league: str
) -> None:
    """Window 5: both flags fire (``fragile_both``). Window 20 on the same log: neither
    does (``holds``), so a constant cannot pass. Window 5 with every marker false: only
    leave-one-out fires, so the overtime flag reads the markers. Season: one sample."""
    line = seeded_logs()[league]["line"]
    for request, (_, _, expected) in EXPECTED.items():
        body = _seeded_request(seeded, world, league, request)
        stress = body["trend_stress"]
        served = {output: at_path(stress, OUTPUT_PATHS[output]) for output in expected}
        assert served == expected, (league, request)
        # Graded on the consensus line of the four offers, which is also the season median.
        assert body["hit_rate"]["line_source"] == "consensus", (league, request)
        assert body["hit_rate"]["line"] == line
        rate = body["hit_rate"]
        assert stress["recent"] == {
            "over_count": rate["over_count"],
            "sample_size": rate["sample_size"],
            "rate": rate["rate"],
        }
        assert stress["material_change"] == 0.1
        assert stress["as_of"] == "2026-03-14T19:30:00Z"
    fired = _seeded_request(seeded, world, league, "window_5")["trend_stress"]
    assert fired["leave_one_out"]["flag"] is True and fired["overtime"]["flag"] is True


def _synthetic_board(make_settings: SettingsFactory, provider: Any) -> Board:
    return Board(provider, make_settings(), NoCache())


def test_flags_fire_on_the_synthetic_logs(make_settings: SettingsFactory) -> None:
    """The same, on the logs the API serves: every synthetic player and market, windows 5,
    10, 20 and season. Leave-one-out fires in every league; overtime in each league that
    plays overtime (the generator plays no extra time in soccer, so it never fires there)."""
    provider = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW)
    board = _synthetic_board(make_settings, provider)
    loo: dict[str, int] = dict.fromkeys(LEAGUES, 0)
    ot: dict[str, int] = dict.fromkeys(LEAGUES, 0)
    for player in provider.list_players():
        for market in player.prop_markets:
            for window in ("5", "10", "20", "season"):
                stress = board.player_props(player, market, window, trend_stress=True).trend_stress
                assert stress is not None
                loo[player.league] += bool(stress.leave_one_out.flag)
                ot[player.league] += bool(stress.overtime.flag)
    assert all(loo[league] > 0 for league in LEAGUES), loo
    assert all(ot[league] > 0 for league in ("nba", "nfl", "mlb", "nhl")), ot
    assert ot["soccer"] == 0


def test_threshold_is_a_documented_constant(
    seeded: TestClient, world: ControlledProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    literal = "TREND_MATERIAL_CHANGE = Fraction(1, 10)"
    assert Fraction(1, 10) == props.TREND_MATERIAL_CHANGE
    assert literal in (REPO / "docs" / "features" / "f10.md").read_text(encoding="utf-8")
    assert literal in (SRC.parents[1] / "docs" / "QUANT_METHODOLOGY.md").read_text("utf-8")
    assert literal in (SRC / "quant" / "props.py").read_text(encoding="utf-8")
    monkeypatch.setattr(props, "TREND_MATERIAL_CHANGE", Fraction(1, 4))
    stress = _seeded_request(seeded, world, "nba", "window_5")["trend_stress"]
    assert stress["leave_one_out"]["flag"] is False and stress["overtime"]["flag"] is False
    assert stress["verdict"] == "holds" and stress["material_change"] == 0.25


# ------------------------------------------------------------------- guards
def _values(entries: list[Any], market: str) -> list[float]:
    return [e.stats[market] for e in entries if market in e.stats]


def _rounded(values: list[float], line: float) -> float | None:
    rate = hit_rate(values, line, "over").rate
    return None if rate is None else round(rate, 4)


def test_stress_agrees_with_the_analyzer(make_settings: SettingsFactory) -> None:
    """Every stress number against existing code: the analyzer's hit rate (recent and, with
    ``window=season``, baseline), ``quant.hitrate`` on the values with one game removed,
    the brute-force drop of every baseline position, the hit rate of the games that
    ended in regulation (markers from the provider's entries) and the verdict table."""
    provider = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW)
    board = _synthetic_board(make_settings, provider)
    checked = 0
    for league in LEAGUES:
        for player in provider.list_players(league=league)[:4]:
            entries = provider.get_player_game_log(player.id)
            for market in player.prop_markets:
                tagged = [[*row, i] for i, row in enumerate(codecs.trend_log(entries, market))]
                for split in ("all", "home"):
                    season = board.player_props(player, market, "season", split).hit_rate
                    for window in ("5", "10", "20", "season"):
                        answer = board.player_props(
                            player, market, window, split, trend_stress=True
                        )
                        stress = answer.trend_stress
                        assert stress is not None
                        rate, line = answer.hit_rate, answer.hit_rate.line
                        opponent = answer.opponent.id if answer.opponent else None
                        recent = props.select_games(tagged, window, split, opponent)
                        base = props.select_games(tagged, "season", split, opponent)
                        assert (stress.recent.over_count, stress.recent.sample_size) == (
                            rate.over_count,
                            rate.sample_size,
                        )
                        assert stress.recent.rate == rate.rate
                        assert (stress.baseline.over_count, stress.baseline.sample_size) == (
                            season.over_count,
                            season.sample_size,
                        )
                        assert (stress.baseline.rate, stress.baseline.ci_low) == (
                            season.rate,
                            season.ci_low,
                        )
                        assert stress.baseline.ci_high == season.ci_high
                        hits = [r for r in recent if r[3] > line]
                        misses = [r for r in recent if r[3] < line]
                        if rate.sample_size > 1:
                            dropped = [
                                _rounded([r[3] for r in recent if r is not gone], line)
                                for gone in (hits[:1] + misses[:1])
                            ]
                            assert stress.leave_one_out.rate_low == min(dropped)
                            assert stress.leave_one_out.rate_high == max(dropped)
                        base_hits = [r for r in base if r[3] > line]
                        base_misses = [r for r in base if r[3] < line]
                        if rate.sample_size > 0 and season.sample_size > 1:
                            dropped = [
                                _rounded([r[3] for r in base if r is not gone], line)
                                for gone in (base_hits[:1] + base_misses[:1])
                            ]
                            assert stress.leave_one_out.baseline_rate_low == min(dropped)
                            assert stress.leave_one_out.baseline_rate_high == max(dropped)
                        log = [row[:5] for row in tagged]
                        assert stress.leave_one_out.flag == brute_force_loo(
                            [[*row, i] for i, row in enumerate(log)],
                            window,
                            split,
                            opponent,
                            line,
                        )
                        assert stress.overtime.reported is True
                        assert stress.overtime.recent is not None
                        assert stress.overtime.recent.rate == _rounded(
                            [r[3] for r in recent if r[4] is False], line
                        )
                        assert stress.overtime.baseline is not None
                        assert stress.overtime.baseline.rate == _rounded(
                            [r[3] for r in base if r[4] is False], line
                        )
                        assert stress.verdict == expected_verdict(stress.model_dump())
                        checked += 1
    assert checked > 250


def test_overtime_not_reported_is_not_guessed(
    make_app: AppFactory, world: ControlledProvider
) -> None:
    player = "plr_nhl_frh_1"
    original = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW).get_player_game_log(player)
    params = {"market": "shots", "window": "5", **ON}
    with TestClient(make_app(provider=world)) as client:
        _flag(client.app, "trend_stress", True)
        before = client.get(f"/v1/players/{player}/props", params=params).json()["trend_stress"]
        log = list(original)
        log[30] = log[30].model_copy(update={"overtime": None})  # outside the window
        world.set_game_log(player, log)
        client.app.state.cache.clear()  # type: ignore[attr-defined]
        after = client.get(f"/v1/players/{player}/props", params=params).json()["trend_stress"]
    assert after["overtime"] == {
        "reported": False,
        "unknown_games": 1,
        "recent_games": None,
        "baseline_games": None,
        "recent": None,
        "baseline": None,
        "flag": None,
    }
    assert after["leave_one_out"] == before["leave_one_out"]
    assert after["recent"] == before["recent"] and after["baseline"] == before["baseline"]
    assert after["verdict"] in ("fragile_loo", "holds_ot_unknown")


def test_replay_provider_reports_no_overtime(make_app: AppFactory) -> None:
    provider = ReplayProvider(replay_dataset(), shift_days=SHIFT_DAYS, clock=lambda: shifted(4, -2))
    player = "plr_nfl_pqb"
    assert provider.get_player_game_log(player)
    assert all(entry.overtime is None for entry in provider.get_player_game_log(player))
    with TestClient(make_app(provider=provider)) as client:
        _flag(client.app, "trend_stress", True)
        stress = client.get(f"/v1/players/{player}/props", params=ON).json()["trend_stress"]
    assert stress["overtime"]["reported"] is False
    assert stress["overtime"]["unknown_games"] == stress["baseline"]["sample_size"] > 0
    assert stress["verdict"] in ("fragile_loo", "holds_ot_unknown")


def _callee(node: ast.Call) -> str | None:
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)


_BUILDERS = {"model_validate", "model_validate_json", "model_construct", "model_copy"}


def _built(node: ast.Call) -> str | None:
    """The model a call builds: by its name, or through one of pydantic's ``model_*``
    constructors on it, as F09's one-place test reads them."""
    name = _callee(node)
    if name in ("TrendStressOut", "PlayerPropsOut"):
        return name
    func = node.func
    if name in _BUILDERS and isinstance(func, ast.Attribute):
        owner = func.value
        model = owner.id if isinstance(owner, ast.Name) else getattr(owner, "attr", None)
        if model in ("TrendStressOut", "PlayerPropsOut"):
            return model
    return None


def test_built_in_one_place() -> None:
    """Only ``Board._trend_stress`` runs ``prop.trend_stress`` or builds ``TrendStressOut``,
    and only ``Board.player_props`` builds ``PlayerPropsOut``, in any function, ``async``
    or not, by name or through a ``model_*`` constructor."""
    found: dict[str, set[str]] = {"calc": set(), "TrendStressOut": set(), "PlayerPropsOut": set()}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for scope in ast.walk(tree):
            if not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            where = f"{path.relative_to(SRC).as_posix()}:{scope.name}"
            for node in ast.walk(scope):
                if not isinstance(node, ast.Call):
                    continue
                name = _callee(node)
                model = _built(node)
                if model is not None:
                    found[model].add(where)
                if name in ("calc", "run") and any(
                    isinstance(a, ast.Constant) and a.value == "prop.trend_stress"
                    for a in node.args
                ):
                    found["calc"].add(where)
    assert found == {
        "calc": {"board.py:_trend_stress"},
        "TrendStressOut": {"board.py:_trend_stress"},
        "PlayerPropsOut": {"board.py:player_props"},
    }


def test_consistency_check_refuses(seeded: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    method = registry.get("prop.trend_stress")

    def lying(**kwargs: Any) -> dict[str, Any]:
        out = props.trend_stress(**kwargs)
        return {**out, "recent_sample_size": out["recent_sample_size"] + 1}

    monkeypatch.setitem(
        registry.REGISTRY,
        (method.id, method.version),
        registry.Method(
            method.id,
            method.version,
            lying,
            method.inputs,
            method.outputs,
            method.summary,
            method.sample,
        ),
    )
    path = "/v1/players/plr_nba_hct_1/props"
    refused = seeded.get(path, params=ON)
    assert refused.status_code == 500
    assert refused.json()["error"]["code"] == "trend_stress_incomplete"
    assert seeded.get(path).status_code == 200


def _statements(client: TestClient) -> tuple[list[str], Callable[[], None]]:
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(" ".join(statement.split()))

    engine = client.app.state.engine  # type: ignore[attr-defined]
    event.listen(engine, "before_cursor_execute", record)
    return seen, lambda: event.remove(engine, "before_cursor_execute", record)


def test_flag_off_is_todays_behaviour(make_app: AppFactory) -> None:
    """Flag off, with and without the parameter: the P0.2 baseline body byte for byte.
    Without the parameter: the SQL recorded before P0.2 (none); with it, exactly one
    ``feature_flags`` read. Flag on without the parameter: the baseline bytes, no SQL."""
    (case,) = [c for c in _BASELINE_CASES if c.name == "player_props_10_all"]
    expected = baseline_path(case).read_bytes()
    recorded = json.loads(STATEMENTS_PATH.read_text())[case.name]
    with case_clients(make_app) as clients:
        client = clients("frozen")
        for params, reads in (({}, recorded), (ON, None)):
            seen, stop = _statements(client)
            response = client.get(case.path, params={**case.params, **params})
            stop()
            assert response.status_code == 200 and response.content == expected, params
            if reads is not None:
                assert seen == reads
            else:
                assert len(seen) == 1 and "feature_flags" in seen[0].lower()
        _flag(client.app, "trend_stress", True)
        seen, stop = _statements(client)
        response = client.get(case.path, params=case.params)
        stop()
        assert response.content == expected and seen == recorded


def test_signed_in_request_without_the_parameter_reads_nothing_new(
    seeded: TestClient,
) -> None:
    """The account is read only once the parameter is sent and the flag is on, so a
    signed-in request without the parameter runs the queries it ran before (the viewer's
    suppression check only)."""
    token = register(seeded, "sam@example.test")["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    path = "/v1/players/plr_nba_hct_1/props"
    seen, stop = _statements(seeded)
    seeded.get(path, headers=headers)
    stop()
    assert not any(" from users" in s.lower() for s in seen), seen
    seen, stop = _statements(seeded)
    seeded.get(path, headers=headers, params=ON)
    stop()
    assert any(" from users" in s.lower() for s in seen), seen


def test_malformed_parameter_is_422(seeded: TestClient) -> None:
    path = "/v1/players/plr_nba_hct_1/props"
    for enabled in (True, False):
        _flag(seeded.app, "trend_stress", enabled)
        response = seeded.get(path, params={"trend_stress": "maybe"})
        assert response.status_code == 422, enabled
        assert "trend_stress" not in seeded.get(path, params={"trend_stress": "false"}).json()


# ------------------------------------------------------------------- the entitlement
def _token(app: Any, user_id: str, *, version: int = 0, issued: datetime | None = None) -> str:
    settings = app.state.settings
    token, _ = create_access_token(
        user_id, "user", settings.jwt_secret, settings.jwt_ttl_minutes, issued, version
    )
    return token


def _account(client: TestClient, email: str, plan: str = "free") -> tuple[str, str]:
    body = register(client, email)
    user_id = client.get(
        "/v1/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    ).json()["id"]
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        assert user is not None
        user.plan = plan
        db.commit()
    return user_id, body["access_token"]


def _change(client: TestClient, user_id: str, **values: Any) -> None:
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, user_id)
        assert user is not None
        for name, value in values.items():
            setattr(user, name, value)
        db.commit()


def _member(client: TestClient, token: str | None) -> bool:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = client.get("/v1/players/plr_nba_hct_1/props", params=ON, headers=headers)
    assert response.status_code == 200, response.text
    return "trend_stress" in response.json()


def test_entitlement_decides(seeded: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    app = seeded.app
    _flag(app, "premium_gating", True)
    free_id, free_token = _account(seeded, "free@example.test")
    assert _member(seeded, None) and _member(seeded, free_token)  # the shipped catalog: free

    monkeypatch.setitem(
        catalog.CATALOG,
        "trend_stress",
        Feature(free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)),
    )
    premium_id, premium_token = _account(seeded, "premium@example.test", "premium")
    assert not _member(seeded, None) and not _member(seeded, free_token)
    assert _member(seeded, premium_token)
    # A visitor, never a 401: malformed, wrongly signed, expired.
    assert not _member(seeded, "not-a-token")
    assert not _member(seeded, premium_token[:-4] + "AAAA")
    expired = _token(app, premium_id, issued=datetime(2020, 1, 1, tzinfo=UTC))
    assert not _member(seeded, expired)
    # After logout (the token version is bumped): the old token is a visitor.
    logout = seeded.post("/v1/auth/logout", headers={"Authorization": f"Bearer {premium_token}"})
    assert logout.status_code == 204
    assert not _member(seeded, premium_token)
    fresh = seeded.post(
        "/v1/auth/login", json={"email": "premium@example.test", "password": PASSWORD}
    ).json()["access_token"]
    assert _member(seeded, fresh)
    # After a password change.
    changed = seeded.post(
        "/v1/me/password",
        json={"current_password": PASSWORD, "new_password": "another-long-password"},
        headers={"Authorization": f"Bearer {fresh}"},
    )
    assert changed.status_code == 200, changed.text
    assert not _member(seeded, fresh)
    current = changed.json()["access_token"]
    assert _member(seeded, current)
    # Suspended, inactive, deleted.
    _change(seeded, premium_id, status="suspended")
    assert not _member(seeded, current)
    _change(seeded, premium_id, status="active", is_active=False)
    assert not _member(seeded, current)
    _change(seeded, premium_id, is_active=True)
    assert _member(seeded, current)
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        user = db.get(User, premium_id)
        assert user is not None
        db.delete(user)
        db.commit()
    assert not _member(seeded, current)
    assert free_id


def test_optional_account_matches_authenticate(seeded: TestClient) -> None:
    """For every token case, the strict reader returns the user exactly when
    ``get_optional_user`` returns it without raising, and ``None`` otherwise."""
    from fastapi.security import HTTPAuthorizationCredentials
    from starlette.requests import Request

    app = seeded.app
    user_id, token = _account(seeded, "case@example.test")
    gone_id, gone_token = _account(seeded, "gone@example.test")
    settings: Settings = app.state.settings  # type: ignore[attr-defined]
    with app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.delete(db.get(User, gone_id))
        db.commit()
    cases: dict[str, Callable[[], str | None]] = {
        "none": lambda: None,
        "malformed": lambda: "garbage",
        "wrong_signature": lambda: token[:-4] + "AAAA",
        "expired": lambda: _token(app, user_id, issued=datetime(2020, 1, 1, tzinfo=UTC)),
        "deleted": lambda: gone_token,
        "valid": lambda: token,
    }
    states: dict[str, dict[str, Any]] = {
        "inactive": {"is_active": False},
        "version_bumped": {"token_version": 5},
        "suspended": {"status": "suspended"},
    }
    request = Request({"type": "http", "headers": [], "client": ("1.2.3.4", 1)})

    def both(raw: str | None) -> tuple[Any, Any]:
        credentials = (
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=raw) if raw else None
        )
        with app.state.session_factory() as db:  # type: ignore[attr-defined]
            strict = optional_account(db, settings, credentials)
            try:
                lenient = get_optional_user(request, db, settings, credentials)
            except ApiError:
                lenient = None
            return (strict and strict.id), (lenient and lenient.id)

    for name, make in cases.items():
        strict, reference = both(make())
        assert strict == reference, name
    for name, values in states.items():
        _change(seeded, user_id, **values)
        strict, reference = both(token)
        assert strict is None and reference is None, name
        _change(seeded, user_id, is_active=True, token_version=0, status="active")
    assert both(token) == (user_id, user_id)


def test_one_gate_for_flagged_members() -> None:
    """Each flagged member's switch (this item's and F09's ``stress``) is built by
    ``flagged_member``; only that module calls ``entitlements_of`` on
    ``optional_account``'s answer; P0.6's lenient ``_viewer_id`` is read only by the
    suppression hook's dependency."""
    from oddvex_api import consensus_stress
    from oddvex_api.flagged_member import flagged_member

    for switch, param in (
        (trend_module.TrendStressDep, "trend_stress"),
        (consensus_stress.StressDep, "stress"),
    ):
        dependency = switch.__metadata__[0].dependency
        assert dependency.__qualname__.startswith(flagged_member.__qualname__)
        assert dependency.__name__ == f"flagged_member_{param}"
    callers: set[str] = set()
    viewer_readers: set[str] = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        relative = path.relative_to(SRC).as_posix()
        for scope in ast.walk(tree):
            if not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            calls = [n for n in ast.walk(scope) if isinstance(n, ast.Call)]
            names = {_callee(n) for n in calls}
            if "entitlements_of" in names and "optional_account" in names:
                callers.add(relative)
            if any(isinstance(n, ast.Name) and n.id == "_viewer_id" for n in ast.walk(scope)):
                viewer_readers.add(f"{relative}:{scope.name}")
    assert callers == {"flagged_member.py"}
    assert viewer_readers == {"deps.py:get_viewer"}


# ------------------------------------------------------------------- provenance
def test_stress_and_analyzer_come_from_one_read(seeded: TestClient) -> None:
    _flag(seeded.app, "calculation_provenance", True)
    player = "plr_nhl_frh_1"
    body = seeded.get(
        f"/v1/players/{player}/props",
        params={"market": "shots", "window": "5", "provenance": "true", **ON},
    ).json()
    parent, member = body["provenance"], body["trend_stress"]["provenance"]
    assert member["inputs"]["offers"] == parent["inputs"]["offers"]
    assert member["inputs"]["clock"] == parent["inputs"]["clock"]
    trend_log = member["inputs"]["trend_log"]
    assert [row[:4] for row in trend_log] == parent["inputs"]["log"]
    entries = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW).get_player_game_log(player)
    assert [row[4] for row in trend_log] == [e.overtime for e in entries if "shots" in e.stats]
    assert [call["method"] for call in member["calls"]] == ["prop.trend_stress"]
    assert member["calls"][0]["args"] == {"window": "5", "split": "all", "opponent": "team_nhl_wtb"}
    assert len(member["fields"]) == 29


def test_synthetic_markers_follow_the_score_model() -> None:
    """``overtime`` is true exactly for a game that was level after regulation in a league
    without draws; soccer never; the same seed and clock give the same markers."""
    provider = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW)
    again = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW)
    seen = 0
    for player in provider.list_players()[::7]:
        log = provider.get_player_game_log(player.id)
        assert [e.overtime for e in log] == [
            e.overtime for e in again.get_player_game_log(player.id)
        ]
        for entry in log:
            core = provider._core_by_id(entry.event_id)
            assert core is not None
            level = core.cfg.has_draw is False and (
                sum(n * p for n, (p, _) in zip(core.home_plays, core.cfg.scoring, strict=True))
                == sum(n * p for n, (p, _) in zip(core.away_plays, core.cfg.scoring, strict=True))
            )
            assert entry.overtime is level, entry.event_id
            if level:
                assert abs(core.final_home - core.final_away) == core.cfg.overtime_points
                seen += 1
            if player.league == "soccer":
                assert entry.overtime is False
    assert seen > 0


def test_game_log_with_overtime_is_bounded_like_before() -> None:
    """The 30 s game log cache entry keeps its key and holds one more small field per game."""
    provider = SyntheticProvider(seed=SEED, clock=lambda: FROZEN_NOW)
    log = provider.get_player_game_log("plr_nba_hct_1")
    assert len(log) == 40
    assert set(log[0].model_dump()) - {"overtime"} == {
        "provider",
        "provider_id",
        "fetched_at",
        "player_id",
        "event_id",
        "game_time",
        "opponent_team_id",
        "is_home",
        "stats",
    }
    assert timedelta(0) <= FROZEN_NOW - log[0].game_time
    assert select  # imported for the statement helpers above
