"""P0.6 "Done when": a test proves a suppressed user receives nothing on any channel.

One scenario per mode (not quiet, the user's own Quiet Mode, a plan's quiet). Every
sender in the product runs through its real entry point: the worker's alert script, the
evaluate route, the evaluation on reading notifications, placing a bet (the weekly stake
reminder), auto-settlement, an account import, another member's comment and follow, and
the pick-grading script. Not quiet: every notification kind arrives (so a kind added
without a scenario here fails). Quiet: nothing arrives, in the app or by email.

The walkers below make a new channel or sender that skips the hook fail a test.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
import pkgutil
import types
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import oddvex_api
from oddvex_api.db import AlertRule, AuditLog, EmailOutbox, Notification
from oddvex_api.mailer import sender as mailer_sender
from oddvex_api.mailer.sender import EmailSender, OutboxEmailSender, OutgoingEmail
from oddvex_api.notifications import channels as notification_channels
from oddvex_api.notifications import service as notifications
from oddvex_api.notifications import templates
from oddvex_api.notifications.channels import InAppChannel, NotificationChannel
from oddvex_api.notifications.schemas import NOTIFICATION_KINDS
from oddvex_api.suppression import registry
from oddvex_api.suppression.walkers import (
    channel_classes,
    hook_bypasses,
    unhooked_senders,
)

from .community_support import COMMUNITY_APP, enable, fresh, member, post_pick, priced, upcoming
from .conftest import PASSWORD
from .fakes import ControlledProvider, moneyline, spread
from .suppression_support import MODES, SUPPRESSED_MODES, enable_hook, end_quiet, make_quiet

Headers = dict[str, str]
API_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = Path(oddvex_api.__file__).resolve().parent


def _script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(
        f"{name}_script_p0_6", API_ROOT / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def world() -> ControlledProvider:
    return ControlledProvider()


@pytest.fixture
def app(make_app: Any, world: ControlledProvider) -> FastAPI:
    return make_app(provider=world, alert_eval_min_seconds=0, **COMMUNITY_APP)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def _me(client: TestClient, headers: Headers) -> str:
    return str(client.get("/v1/me", headers=headers).json()["id"])


def _alert(client: TestClient, headers: Headers, body: dict[str, Any]) -> str:
    response = client.post("/v1/alerts", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _notification_kinds(app: FastAPI, user_id: str) -> list[str]:
    with app.state.session_factory() as db:
        return sorted(db.scalars(select(Notification.kind).where(Notification.user_id == user_id)))


def _emails(app: FastAPI, user_id: str) -> int:
    with app.state.session_factory() as db:
        return int(
            db.scalar(
                select(func.count()).select_from(EmailOutbox).where(EmailOutbox.user_id == user_id)
            )
            or 0
        )


# ------------------------------------------------------------------ the scenario
@pytest.mark.parametrize("mode", MODES)
def test_suppressed_user_receives_nothing_on_any_channel(
    mode: str, app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    enable(client)  # the community, so its three kinds can be created
    enable_hook(app)
    ada = member(client, "ada")
    grace = member(client, "grace")
    ada_id = _me(client, ada)

    # --- set-up while Ada is not quiet: rules, a pick, a reminder, an import account.
    first, second, third = (upcoming(world, index=i) for i in range(3))
    assert first.start_time - world.current > timedelta(minutes=31)
    priced(world, first)
    pick = post_pick(client, ada, first)
    world.set_odds(second.id, "moneyline", [fresh("northline", moneyline(120, -140))])
    price_rule = _alert(
        client,
        ada,
        {
            "kind": "price_at_least",
            "event_id": second.id,
            "market": "moneyline",
            "outcome_key": "home",
            "threshold": 145,
        },
    )
    line_quotes = [fresh(book, spread(-3.5)) for book in ("northline", "cardinal", "summit")]
    world.set_odds(third.id, "spread", line_quotes)
    line_rule = _alert(
        client,
        ada,
        {
            "kind": "line_move",
            "event_id": third.id,
            "market": "spread",
            "outcome_key": "home",
            "min_move": 1,
        },
    )
    start_rule = _alert(
        client, ada, {"kind": "game_start", "event_id": first.id, "minutes_before": 30}
    )
    final_rule = _alert(client, ada, {"kind": "game_final", "event_id": first.id})
    reminder = client.put(
        "/v1/me/stake-reminder", json={"weekly_stake_threshold": 100}, headers=ada
    )
    assert reminder.status_code == 200
    connection = client.post("/v1/sync/connections", json={}, headers=ada).json()
    emails_before = _emails(app, ada_id)
    assert _notification_kinds(app, ada_id) == []

    make_quiet(app, ada_id, mode, world.now())

    # --- every sender, through its real entry point.
    # 1. The worker's script: a price alert and a line move come due.
    world.set_odds(second.id, "moneyline", [fresh("northline", moneyline(150, -170))])
    world.set_odds(
        third.id, "spread", [fresh(b, spread(-5.5)) for b in ("northline", "cardinal", "summit")]
    )
    settings = app.state.settings
    worker = _script("evaluate_alerts").run(settings, provider=world)
    assert worker["failed"] == 0 and worker["evaluated"] == 4
    # 2. The evaluate route: the game-start alert comes due.
    world.current = first.start_time - timedelta(minutes=30)
    evaluated = client.post("/v1/alerts/evaluate", headers=ada)
    assert evaluated.status_code == 200, evaluated.text
    # 3. Placing a bet: it crosses the weekly threshold (the stake reminder).
    final_event = world.list_events(league="nba", status="final")[0]
    assert final_event.score is not None
    winner = "home" if final_event.score.home > final_event.score.away else "away"
    bet = client.post(
        "/v1/bets",
        json={
            "bet_type": "straight",
            "stake": 150,
            "sportsbook": "Northline",
            "placed_at": world.current.isoformat(),
            "legs": [
                {
                    "selection": f"moneyline {winner}",
                    "market": "moneyline",
                    "event_id": final_event.id,
                    "outcome_key": winner,
                    "odds": 120,
                }
            ],
        },
        headers=ada,
    )
    assert bet.status_code == 201, bet.text
    # 4. Auto-settlement settles it.
    settled = client.post("/v1/bets/auto-settle", headers=ada)
    assert settled.status_code == 200 and len(settled.json()["settled"]) == 1
    # 5. An account import finishes.
    run = client.post(f"/v1/sync/connections/{connection['id']}/sync", headers=ada)
    assert run.status_code == 200, run.text
    # 6. Another member comments on Ada's pick and follows her.
    comment = client.post(
        f"/v1/community/picks/{pick['id']}/comments", json={"body": "Good read."}, headers=grace
    )
    assert comment.status_code == 201, comment.text
    follow = client.post("/v1/community/follows/ada", headers=grace)
    assert follow.status_code in (200, 201), follow.text
    # 7. The game ends: reading notifications evaluates the final-score alert.
    world.finish(first.id, home=110, away=101)
    world.current = first.start_time + timedelta(hours=4)
    read = client.get("/v1/notifications", headers=ada)
    assert read.status_code == 200, read.text
    # 8. The grading script grades Ada's pick.
    graded = _script("grade_picks").run(settings, provider=world)
    assert graded["graded"] == 1

    kinds = _notification_kinds(app, ada_id)
    if mode == "none":
        # Every kind the product has arrived: a kind without a scenario here fails.
        assert set(kinds) == set(NOTIFICATION_KINDS), kinds
        assert _emails(app, ada_id) == emails_before  # no notification email exists today
        return

    assert kinds == []
    assert read.json() == {"items": [], "unread_count": 0, "next_before": None}
    assert _emails(app, ada_id) == emails_before
    with app.state.session_factory() as db:
        # Schedule and result rules were evaluated, not held back: they are used up, so
        # nothing stale arrives when the quiet ends. Market rules were not read at all
        # (the alerts list must not show a crossing): they stay active and fire on the
        # current market after the quiet.
        states = {
            rule.id: rule.state
            for rule in db.scalars(select(AlertRule).where(AlertRule.user_id == ada_id))
        }
        assert states == {
            price_rule: "active",
            line_rule: "active",
            start_rule: "triggered",
            final_rule: "triggered",
        }
        dropped = list(db.scalars(select(AuditLog).where(AuditLog.action == "alert.suppressed")))
        assert sorted(row.details["kind"] for row in dropped) == sorted(  # type: ignore[index]
            ["game_start", "game_final"]
        )
        assert not list(db.scalars(select(AuditLog).where(AuditLog.action == "alert.fired")))
        reminders = list(
            db.scalars(select(AuditLog).where(AuditLog.action == "stake_reminder.reached"))
        )
        assert [row.details["notified"] for row in reminders] == [False]  # type: ignore[index]

    # The same user, unsuppressed again, receives the next notification.
    end_quiet(app, ada_id, world.now())
    again = client.post("/v1/community/follows/ada", headers=member(client, "lin"))
    assert again.status_code in (200, 201), again.text
    assert _notification_kinds(app, ada_id) == ["new_follower"]


def test_a_quiet_that_spans_a_game_final_delivers_nothing_stale_afterwards(
    app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    """A team rule records the game that ended during the quiet as handled; when the
    quiet ends the first pass reports nothing about it. The next game is reported."""
    enable_hook(app)
    ada = {"Authorization": f"Bearer {_register(client)}"}
    ada_id = _me(client, ada)
    live = world.list_events(league="nba", status="live")[0]
    team_id = live.home_team_id
    _alert(client, ada, {"kind": "game_final", "team_id": team_id})

    make_quiet(app, ada_id, "quiet_user", world.now())
    world.finish(live.id, home=88, away=90)
    assert _script("evaluate_alerts").run(app.state.settings, provider=world)["fired"] == 0
    assert _notification_kinds(app, ada_id) == []

    end_quiet(app, ada_id, world.now())
    assert client.get("/v1/notifications", headers=ada).json()["items"] == []
    assert client.post("/v1/alerts/evaluate", headers=ada).json()["fired"] == 0
    nxt = next(
        e
        for e in world.list_events(league="nba", status="upcoming")
        if team_id in (e.home_team_id, e.away_team_id)
    )
    world.finish(nxt.id, home=1, away=2)
    (item,) = client.get("/v1/notifications", headers=ada).json()["items"]
    assert item["kind"] == "game_final" and item["data"]["event_id"] == nxt.id


def _register(client: TestClient, email: str = "solo@example.test") -> str:
    response = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "display_name": "Solo",
            "age_confirmed": True,
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["access_token"])


def test_flag_off_delivers_to_a_quiet_user_exactly_as_today(
    app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    ada = {"Authorization": f"Bearer {_register(client)}"}
    ada_id = _me(client, ada)
    make_quiet(app, ada_id, "quiet_user", world.now())  # quiet, but the hook is off
    event = upcoming(world)
    world.set_odds(event.id, "moneyline", [fresh("northline", moneyline(150, -170))])
    _alert(
        client,
        ada,
        {
            "kind": "price_at_least",
            "event_id": event.id,
            "market": "moneyline",
            "outcome_key": "home",
            "threshold": 145,
        },
    )
    assert client.post("/v1/alerts/evaluate", headers=ada).json()["fired"] == 1
    assert _notification_kinds(app, ada_id) == ["price_alert"]
    with app.state.session_factory() as db:
        draft = templates.new_follower(follower_id="x" * 32, handle="zed")
        assert notifications.notify(db, ada_id, draft, now=world.now()) == "delivered"


# ------------------------------------------------------------------------- email
def test_account_emails_still_arrive_while_quiet(
    app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    """Verify-email and password-reset are account controls the user asked for (OQ-46)."""
    enable_hook(app)
    token = _register(client)
    ada_id = _me(client, {"Authorization": f"Bearer {token}"})
    make_quiet(app, ada_id, "quiet_user", world.now())
    before = _emails(app, ada_id)
    again = client.post(
        "/v1/auth/verify-email/request", headers={"Authorization": f"Bearer {token}"}
    )
    assert again.status_code == 202, again.text
    reset = client.post("/v1/auth/password-reset/request", json={"email": "solo@example.test"})
    assert reset.status_code == 202
    assert _emails(app, ada_id) == before + 2
    assert set(registry.ACCOUNT_EMAILS) == {"verify_email", "password_reset"}
    assert all(reason.strip() for reason in registry.ACCOUNT_EMAILS.values())


@pytest.mark.parametrize("mode", SUPPRESSED_MODES)
def test_any_other_email_to_a_quiet_user_is_dropped(
    mode: str, app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    enable_hook(app)
    ada_id = _me(client, {"Authorization": f"Bearer {_register(client)}"})
    message = OutgoingEmail(
        user_id=ada_id,
        to="solo@example.test",
        template="weekly_digest",  # synthetic: no such email exists today
        subject="Your week",
        body_text="Your week in OddVex. https://example.test/x",
        link="https://example.test/x",
    )
    sender = OutboxEmailSender(keep_links=True)
    before = _emails(app, ada_id)
    with app.state.session_factory() as db:
        make_quiet(app, ada_id, mode, world.now())
        assert sender.send(db, message, now=world.now()) is False
        db.commit()
    assert _emails(app, ada_id) == before
    end_quiet(app, ada_id, world.now())
    with app.state.session_factory() as db:
        assert sender.send(db, message, now=world.now()) is True
        db.commit()
    assert _emails(app, ada_id) == before + 1


# ----------------------------------------------------------------------- walkers
def _all_modules() -> list[types.ModuleType]:
    modules = [oddvex_api]
    for info in pkgutil.walk_packages(oddvex_api.__path__, prefix="oddvex_api."):
        modules.append(importlib.import_module(info.name))
    return modules


def test_every_channel_and_sender_class_goes_through_the_hook() -> None:
    """Every class in the package with a ``deliver`` or ``send`` method is a subclass of
    the hooked bases (or a listed non-channel), and a suppressed call never reaches the
    subclass's own delivery."""
    modules = _all_modules()
    assert unhooked_senders(modules) == []
    channels, senders = channel_classes(modules)
    assert InAppChannel in channels
    assert {mailer_sender.OutboxEmailSender, mailer_sender.ResendEmailSender} <= set(senders)
    assert all(reason.strip() for reason in registry.NOT_A_CHANNEL.values())


def test_a_suppressed_delivery_never_reaches_a_channel_or_sender(
    app: FastAPI, client: TestClient, world: ControlledProvider
) -> None:
    enable_hook(app)
    ada_id = _me(client, {"Authorization": f"Bearer {_register(client)}"})
    make_quiet(app, ada_id, "quiet_user", world.now())
    channels, senders = channel_classes(_all_modules())
    draft = templates.new_follower(follower_id="x" * 32, handle="zed")
    message = OutgoingEmail(ada_id, "solo@example.test", "weekly_digest", "s", "b", "l")
    with app.state.session_factory() as db:
        for cls in channels:
            spy = _spy(cls, "_deliver")
            assert spy.deliver(db, ada_id, draft, now=world.now()) == "suppressed", cls
            assert spy.calls == 0, cls
        for cls in senders:
            spy = _spy(cls, "_send")
            assert spy.send(db, message, now=world.now()) is False, cls
            assert spy.calls == 0, cls
        assert notifications.notify(db, ada_id, draft, now=world.now()) == "suppressed"


def _spy(cls: type, method: str) -> Any:
    """An instance of ``cls`` (made without its constructor) whose ``method`` counts calls."""
    instance = object.__new__(cls)
    instance.calls = 0  # type: ignore[attr-defined]

    def record(*args: Any, **kwargs: Any) -> Any:
        instance.calls += 1  # type: ignore[attr-defined]
        return True

    setattr(instance, method, record)
    return instance


def test_the_walker_finds_a_duck_typed_channel() -> None:
    """A push channel that does not subclass the base is reported, whatever its method
    is called."""
    module = types.ModuleType("oddvex_api.fake_push")
    source = (
        "class PushChannel:\n"
        "    name = 'push'\n"
        "    def deliver(self, db, user_id, draft):\n"
        "        return True\n"
        "class Courier:\n"
        "    def send(self, db, message):\n"
        "        return None\n"
    )
    exec(compile(source, "fake_push.py", "exec"), module.__dict__)
    assert sorted(unhooked_senders([module])) == [
        "oddvex_api.fake_push.Courier",
        "oddvex_api.fake_push.PushChannel",
    ]


def test_overriding_the_hooked_method_fails_at_import() -> None:
    with pytest.raises(TypeError, match="deliver"):

        class Sneaky(NotificationChannel):
            name = "sneaky"

            def deliver(self, db: Session, user_id: str, draft: Any, *, now: Any) -> Any:  # type: ignore[override]
                return "delivered"

            def _deliver(self, db: Session, user_id: str, draft: Any) -> bool:
                return True

    with pytest.raises(TypeError, match="send"):

        class SneakySender(EmailSender):
            name = "sneaky"

            def send(self, db: Session, message: Any, *, now: Any) -> bool:  # type: ignore[override]
                return True

            def _send(self, db: Session, message: Any) -> None:
                return None


def test_only_the_hooked_bases_write_notifications_and_emails() -> None:
    """An AST walk over the package: rows go into ``notifications`` only from the in-app
    channel and into ``email_outbox`` only from the email sender module, and nothing
    outside the bases calls ``_deliver`` or ``_send``. A channel called ``push`` or
    ``dispatch``, or a Core insert somewhere else, fails here."""
    assert hook_bypasses(PACKAGE_ROOT) == []


def test_the_table_walker_catches_a_direct_insert(tmp_path: Path) -> None:
    package = tmp_path / "oddvex_api"
    (package / "notifications").mkdir(parents=True)
    (package / "notifications" / "channels.py").write_text("x = 1\n")
    (package / "mailer").mkdir()
    (package / "mailer" / "sender.py").write_text("x = 1\n")
    (package / "digest.py").write_text(
        "from sqlalchemy import insert\n"
        "from .db import EmailOutbox, Notification\n"
        "def push(db, row):\n"
        "    db.add(Notification(**row))\n"
        "def dispatch(db, row):\n"
        "    db.execute(insert(EmailOutbox).values(**row))\n"
        "def sneak(channel, db):\n"
        "    channel._deliver(db, 'u', None)\n"
    )
    found = hook_bypasses(package)
    assert [(item.split(":")[0], item.split(" ", 1)[1]) for item in found] == [
        ("digest.py", "writes Notification outside notifications/channels.py"),
        ("digest.py", "writes EmailOutbox outside mailer/sender.py"),
        ("digest.py", "calls _deliver outside the hooked base"),
    ]


def test_the_table_walker_catches_a_write_through_an_attribute(tmp_path: Path) -> None:
    """``models.Notification(...)``, ``insert(db.EmailOutbox)`` and
    ``models.Notification.__table__`` are writes too."""
    package = tmp_path / "oddvex_api"
    (package / "notifications").mkdir(parents=True)
    (package / "notifications" / "channels.py").write_text("x = 1\n")
    (package / "mailer").mkdir()
    (package / "mailer" / "sender.py").write_text("x = 1\n")
    (package / "digest.py").write_text(
        "from sqlalchemy import insert\n"
        "from . import db as models\n"
        "def push(session, row):\n"
        "    session.add(models.Notification(**row))\n"
        "def dispatch(session, row):\n"
        "    session.execute(insert(models.EmailOutbox).values(**row))\n"
        "def core(session, row):\n"
        "    session.execute(models.Notification.__table__.insert().values(**row))\n"
    )
    found = hook_bypasses(package)
    assert [(item.split(":")[1].split(" ")[0], item.split(" ", 1)[1]) for item in found] == [
        ("4", "writes Notification outside notifications/channels.py"),
        ("6", "writes EmailOutbox outside mailer/sender.py"),
        ("8", "writes Notification outside notifications/channels.py"),
    ]


def test_the_ast_walker_reads_every_module_of_the_package() -> None:
    """The walker parses the files it is given; a syntax error is a failure, not a skip."""
    files = sorted(PACKAGE_ROOT.rglob("*.py"))
    assert len(files) > 100
    for path in files:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert inspect.getsourcefile(notification_channels) is not None
