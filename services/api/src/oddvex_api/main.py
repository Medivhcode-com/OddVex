"""Application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .account import router as account_router
from .alerts import router as alerts_router
from .alerts.throttle import EvaluationThrottle
from .api import admin, data, quant_routes
from .archive import router as archive_router
from .archive.guard import install_archive_guard
from .assistant import router as assistant_router
from .auth import router as auth_router
from .auth.security import configure_password_hashing
from .bets import router as bets_router
from .bettags import router as bettags_router
from .cache import InMemoryTTLCache
from .checkbet import router as checkbet_router
from .community import admin_router as community_admin_router
from .community import router as community_router
from .config import Settings, get_settings
from .db import Base, make_engine, make_session_factory
from .deps import reject_nul_characters
from .entitlements import admin_router as entitlements_admin_router
from .entitlements import router as entitlements_router
from .errors import ErrorResponse, install_error_handlers
from .explain import limits as explain_limits
from .explain import router as explain_router
from .flags import router as flags_router
from .inbox import router as inbox_router
from .leak import router as leak_router
from .logging_config import configure_logging
from .mailer import router as mailer_router
from .mailer.sender import make_sender
from .middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from .notifications import router as notifications_router
from .onboarding import router as onboarding_router
from .profile import router as profile_router
from .providers import ReplayProvider, SportsDataProvider, SyntheticProvider
from .providers.replay import load_replay_dataset
from .quiet import router as quiet_router
from .ratelimit import SlidingWindowRateLimiter
from .records import router as records_router
from .scorecards import router as scorecards_router
from .search import router as search_router
from .suppression.registry import SURFACES
from .suppression.verdict import HEADER
from .sync import SyncRegistry, default_registry
from .sync import router as sync_router
from .today import router as today_router
from .watchlist import router as watchlist_router

logger = logging.getLogger("oddvex.app")

DESCRIPTION = """\
OddVex is a sports-betting **intelligence** API: odds comparison, player-prop research,
betting math and bet tracking. It never accepts, places or facilitates wagers.

**By default all sports data served by this build is synthetic.** Teams, players,
sportsbooks, prices and statistics are fictional and generated deterministically, and
responses carry `data_mode: "synthetic"`. An internal preview mode, `data_mode: "replay"`,
serves real past games shifted in time; its sportsbooks, prices and prop lines are simulated.

Conventions: JSON, snake_case, ISO-8601 UTC timestamps, string ids. Probabilities, holds, ROI
and CLV are fractions (0.05 = 5%) unless the field name ends in `_percent`. Errors use the
envelope `{"error": {"code", "message", "details"?}}`.
"""

TAGS = [
    {"name": "meta", "description": "Service and reference data."},
    {"name": "events", "description": "Events, odds comparison and line history (synthetic)."},
    {"name": "players", "description": "Players and prop research (synthetic)."},
    {"name": "quant", "description": "Calculators. Each response shows its working in `steps`."},
    {"name": "auth", "description": "Accounts. Registration requires a 21+ attestation."},
    {"name": "bets", "description": "Bet tracker. Records bets placed elsewhere; owner-scoped."},
    {"name": "watchlist", "description": "Watched teams, players and events; owner-scoped."},
    {
        "name": "alerts",
        "description": (
            "Alert rules on prices, line moves, game starts and final scores; owner-scoped. "
            "Evaluated on request: there is no background worker."
        ),
    },
    {
        "name": "notifications",
        "description": (
            "In-app notifications, their preferences and the weekly staking reminder "
            "(a reminder, never a limit); owner-scoped."
        ),
    },
    {"name": "sync", "description": "Sportsbook account import. Mock provider only."},
    {"name": "assistant", "description": "Rule-based assistant. No language model."},
    {
        "name": "value",
        "description": (
            "Market discrepancies: best price against the no-vig consensus of the other "
            "sportsbooks (synthetic). A comparison of prices, not a prediction."
        ),
    },
    {
        "name": "community",
        "description": (
            "Research discussion behind the `community` flag (off by default): opt-in "
            "profiles, structured picks graded from final scores, comments, follows, "
            "likes, blocks and reports. No money, no stakes, no paid picks, no links and "
            "no direct messages."
        ),
    },
    {
        "name": "archive",
        "description": (
            "Snapshot archive behind the `snapshot_archive` flag (off by default): book "
            "prices, event state and status records as captured at or before a time, and "
            "the best price at your books when you placed a bet. Read-only."
        ),
    },
    {
        "name": "b2b",
        "description": (
            "For organisation keys, behind the `entitlement_keys` flag (off by default). "
            "Today the only route says what a key includes; there is no data route."
        ),
    },
    {
        "name": "profile",
        "description": (
            "Profile settings behind the `profile_settings` flag (off by default): state, "
            "sportsbooks held, odds format, unit size, display mode, and the Quiet Mode "
            "and Plan Mode state. One document per account, the same on every client; "
            "owner-scoped."
        ),
    },
    {
        "name": "today",
        "description": (
            "Today behind the `today` flag (off by default): up to ten cards built by fixed "
            "rules from your own bets, staking reminder, watchlist and alerts; read-only "
            "and owner-scoped."
        ),
    },
    {
        "name": "scorecards",
        "description": (
            "Open scorecards behind the `open_scorecards` flag (off by default): a public, "
            "append-only record of every value flag in the snapshot archive, its comparison "
            "with the closing line and its result, with sample sizes and intervals. Read-only."
        ),
    },
    {
        "name": "search",
        "description": (
            "Plain-English market search behind the `market_search` flag (off by default): "
            "a phrase in, the market's page or a choice out. Shows no prices."
        ),
    },
    {
        "name": "admin",
        "description": (
            "Administrator routes: overview, users (including the export and the deletion "
            "of an account on its owner's behalf), feature flags, audit log, email outbox "
            "and community moderation. Every change is audited."
        ),
    },
    {
        "name": "dev",
        "description": "Development helpers. Every route here answers 404 in production.",
    },
    {
        "name": "records",
        "description": (
            "Records pack behind the `records_pack` flag (off by default): tax-year winnings "
            "and losses of your settled bets by sportsbook and day, imported statements "
            "compared to the cent, missing periods and a preparer packet. Records, not tax "
            "advice; owner-scoped."
        ),
    },
    {
        "name": "bet-tags",
        "description": (
            "Bet tags behind the `bet_tags` flag (off by default): private labels on your "
            "own bets, set by hand or by bulk rules, results by tag, and the tracker's CSV "
            "export and import; owner-scoped."
        ),
    },
]


def _custom_openapi(app: FastAPI) -> dict[str, Any]:
    """OpenAPI schema with the real error envelope instead of FastAPI's default 422 model."""
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=TAGS,
    )
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    components.setdefault("ErrorBody", ErrorResponse.model_json_schema()["$defs"]["ErrorBody"])
    components.setdefault(
        "ErrorResponse",
        {
            "type": "object",
            "title": "ErrorResponse",
            "required": ["error"],
            "properties": {"error": {"$ref": "#/components/schemas/ErrorBody"}},
        },
    )
    error_ref = {"$ref": "#/components/schemas/ErrorResponse"}
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            for status, response in operation.get("responses", {}).items():
                if status == "422":
                    response["description"] = "Validation error"
                    response["content"] = {"application/json": {"schema": error_ref}}
    components.pop("HTTPValidationError", None)
    components.pop("ValidationError", None)
    _mark_surfaces(schema)
    app.openapi_schema = schema
    return schema


_SUPPRESSED_HEADER_DOC = {
    "description": (
        "Present when the suppression hook (P0.6, flag `suppression_hook`) withheld market "
        "content from this answer because the signed-in viewer is in Quiet Mode: `user` "
        "for their own Quiet Mode, `plan` for a quiet that Plan Mode started. Absent "
        "otherwise."
    ),
    "schema": {"type": "string", "enum": ["user", "plan"]},
}


def _mark_surfaces(schema: dict[str, Any]) -> None:
    """Mark every opportunity surface (``suppression.registry.SURFACES``) with
    ``x-oddvex-surface``, say what it answers while the viewer is suppressed, and document
    the ``X-OddVex-Suppressed`` header on its successful responses."""
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            surface = SURFACES.get(str(operation.get("operationId")))
            if surface is None:
                continue
            operation["x-oddvex-surface"] = surface.key
            operation["description"] = (
                f"{operation.get('description', '').rstrip()}\n\n"
                "**Quiet Mode** (flag `suppression_hook`): while the signed-in viewer is "
                f"suppressed, {surface.suppressed_answer[0].lower()}"
                f"{surface.suppressed_answer[1:]} The answer carries `{HEADER}`."
            ).lstrip()
            for status, response in operation.get("responses", {}).items():
                if str(status).startswith("2"):
                    response.setdefault("headers", {})[HEADER] = _SUPPRESSED_HEADER_DOC


def build_provider(
    settings: Settings, clock: Callable[[], datetime] | None = None
) -> SportsDataProvider:
    """The data provider selected by ``ODDVEX_DATA_PROVIDER`` (synthetic unless set)."""
    if settings.data_provider == "replay":
        return ReplayProvider(
            load_replay_dataset(settings.replay_data_path),
            shift_days=settings.replay_shift_days,
            clock=clock,
            seed=settings.synthetic_seed,
        )
    return SyntheticProvider(seed=settings.synthetic_seed, clock=clock)


def create_app(
    settings: Settings | None = None,
    provider: SportsDataProvider | None = None,
    sync_registry: SyncRegistry | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    settings.validate_for_startup()
    configure_logging(settings.log_level)
    archive_problem = settings.snapshot_settings_problem()
    if archive_problem is not None:
        # Not a reason to stop: the archive is switched off while it lasts (its flag reads
        # as off), and GET /v1/admin/archive/stats names the problem.
        logger.error(
            "snapshot_archive_settings_refused: the archive is off until they are corrected",
            extra={"problem": archive_problem},
        )
    # Process-wide, not per app: bounds the memory argon2 can hold at once (auth/security.py).
    configure_password_hashing(
        settings.password_hash_concurrency, settings.password_hash_wait_seconds
    )

    engine = make_engine(settings.database_url)
    # Archive rows are never updated through the ORM (archive/guard.py).
    install_archive_guard()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.should_auto_create_tables:
            Base.metadata.create_all(engine)
        if settings.auto_seed_demo and not settings.is_production:
            from .seed import seed_demo

            with app.state.session_factory() as session:
                created = seed_demo(
                    session,
                    settings.demo_password,
                    app.state.provider.now(),
                    provider=app.state.provider,
                    settings=settings,
                )
            logger.info("demo_seed", extra={"created_bets": created})
        logger.info("startup", extra={"env": settings.env, "provider": app.state.provider.name})
        yield
        engine.dispose()

    app = FastAPI(
        title="OddVex API",
        version=__version__,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
        # Runs for every route, before the route's own dependencies: no text with a NUL
        # character in it gets as far as a route, and so none reaches the database.
        dependencies=[Depends(reject_nul_characters)],
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.provider = provider or build_provider(settings)
    app.state.cache = InMemoryTTLCache()
    app.state.rate_limiter = SlidingWindowRateLimiter(settings.rate_limit_window_seconds)
    app.state.sync_registry = sync_registry or default_registry()
    app.state.alert_throttle = EvaluationThrottle()
    #: Per-account counters (failed logins per email and client network and per email,
    #: emails per address); see ratelimit.py.
    app.state.account_limiter = SlidingWindowRateLimiter(settings.account_limit_window_seconds)
    #: Community: picks per user per day; comments, reports and follows per user per hour;
    #: and when pending picks were last checked against final scores.
    app.state.community_day_limiter = SlidingWindowRateLimiter(86_400)
    app.state.community_hour_limiter = SlidingWindowRateLimiter(3_600)
    app.state.community_grade_throttle = EvaluationThrottle()
    #: Raises at startup for ODDVEX_EMAIL_PROVIDER=resend: real email is not connected.
    app.state.email_sender = make_sender(settings)

    # Added first = innermost, so a 413 still gets the request id, security and CORS headers.
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_body_bytes,
        # F07: each explain route that takes a body has a limit sized from the largest
        # body a client can send it (explain/limits.py); every other path keeps 64 KiB.
        overrides=explain_limits.body_limits(settings),
    )
    # Added last = outermost, so CORS headers are present on error responses too.
    app.add_middleware(RequestContextMiddleware, production=settings.is_production)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After", HEADER],
        max_age=600,
    )
    install_error_handlers(app)

    app.include_router(data.health_router)
    app.include_router(data.router, prefix="/v1")
    app.include_router(quant_routes.router, prefix="/v1")
    app.include_router(auth_router.router, prefix="/v1")
    app.include_router(account_router.router, prefix="/v1")
    app.include_router(bets_router.router, prefix="/v1")
    app.include_router(watchlist_router.router, prefix="/v1")
    app.include_router(alerts_router.router, prefix="/v1")
    app.include_router(notifications_router.router, prefix="/v1")
    app.include_router(sync_router.router, prefix="/v1")
    app.include_router(assistant_router.router, prefix="/v1")
    app.include_router(admin.router, prefix="/v1")
    app.include_router(flags_router.router, prefix="/v1")
    app.include_router(entitlements_router.router, prefix="/v1")
    app.include_router(mailer_router.router, prefix="/v1")
    app.include_router(community_router.router, prefix="/v1")
    app.include_router(community_admin_router.router, prefix="/v1")
    app.include_router(archive_router.router, prefix="/v1")
    app.include_router(archive_router.admin_router, prefix="/v1")
    app.include_router(entitlements_admin_router.router, prefix="/v1")
    app.include_router(profile_router.router, prefix="/v1")
    app.include_router(checkbet_router.router, prefix="/v1")
    app.include_router(inbox_router.router, prefix="/v1")
    app.include_router(leak_router.router, prefix="/v1")
    app.include_router(today_router.router, prefix="/v1")
    app.include_router(records_router.router, prefix="/v1")
    app.include_router(explain_router.router, prefix="/v1")
    app.include_router(quiet_router.router, prefix="/v1")
    app.include_router(scorecards_router.router, prefix="/v1")
    app.include_router(search_router.router, prefix="/v1")
    app.include_router(onboarding_router.router, prefix="/v1")
    app.include_router(bettags_router.router, prefix="/v1")

    app.openapi = lambda: _custom_openapi(app)  # type: ignore[method-assign]
    return app


def __getattr__(name: str) -> Any:
    """Build ``app`` on first access (``uvicorn oddvex_api.main:app``).

    Lazy so that importing this module, for example to export the OpenAPI
    schema or to call :func:`create_app` in tests, never reads the environment
    or touches a database.
    """
    if name == "app":
        application = create_app()
        globals()["app"] = application
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
