"""P0.5: the ``data_feeds`` flag is the only way to a feed with data.

Off (the default): every consumer gets the feeds that know nothing. On, with the
synthetic sports provider: the synthetic fixture feeds. No module outside the package
imports or names the builder, a fixture, the unknown providers or the guard (a static
scan: names built at run time are a matter for review).
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from oddvex_api.flags import service as flags
from oddvex_api.flags.catalog import KNOWN_FLAGS
from oddvex_api.providers import feeds as feeds_package
from oddvex_api.providers.feeds import DataFeeds, registry
from oddvex_api.providers.feeds import access as access_module
from oddvex_api.providers.feeds.access import FLAG, FeedsDep, feeds_for

from .conftest import ADMIN_EMAIL, AppFactory, admin_headers, set_flag
from .fakes import ControlledProvider

API_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = API_ROOT / "src" / "oddvex_api" / "providers" / "feeds"
#: The modules of the package that code outside it may import: the records and
#: interfaces, and the one module that hands feeds out.
OPEN_MODULES = {
    "oddvex_api.providers.feeds",
    "oddvex_api.providers.feeds.access",
    "oddvex_api.providers.feeds.bundle",
    "oddvex_api.providers.feeds.common",
    "oddvex_api.providers.feeds.lineups",
    "oddvex_api.providers.feeds.box_scores",
    "oddvex_api.providers.feeds.house_rules",
    "oddvex_api.providers.feeds.state_catalog",
    "oddvex_api.providers.feeds.exchange",
    "oddvex_api.providers.feeds.venue_status",
}
#: Names that would let a caller build a feed or reach a fixture without the flag check.
CLOSED_WORDS = (
    "feeds.registry",
    "feeds.fixture",
    "feeds.unknown",
    "feeds.guard",
    "feeds import registry",
    "feeds import fixture",
    "feeds import unknown",
    "feeds import guard",
    "FEED_KINDS",
    "_unknown_feeds",
    "_build_feeds",
    "access.registry",
    "access._registry",
)


def _status(feeds: DataFeeds) -> dict[str, Any]:
    return {
        "market": feeds.state_catalog.get_market_status("CO", "nba", "threes").status,
        "book": feeds.state_catalog.get_book_status("NJ", "northline").status,
        "venue": feeds.venue_status.get_status("quillmark", "NY").status,
        "rules": len(feeds.house_rules.list_rules("northline", "nba", "points")),
        "lineups": len(feeds.lineups.list_status("evt_nba_20260314_3")),
        "box_score": feeds.box_scores.get_box_score("evt_nba_20260314_3") is not None,
        "contracts": len(feeds.exchange.list_contracts("evt_nba_20260315_1")),
        "provider": feeds.state_catalog.name,
    }


NOTHING = {
    "market": "unknown",
    "book": "unknown",
    "venue": "unknown",
    "rules": 0,
    "lineups": 0,
    "box_score": False,
    "contracts": 0,
    "provider": "none",
}
FIXTURES = {
    "market": "not_approved",
    "book": "licensed",
    "venue": "under_order",
    "rules": 3,
    "lineups": 9,
    "box_score": True,
    "contracts": 2,
    "provider": "fixture",
}


def knows_nothing(feeds: DataFeeds, sports: Any) -> bool:
    """Every feed is the guarded provider that knows nothing, on the sports clock."""
    return all(
        type(getattr(feeds, kind.name)) is kind.guard
        and getattr(feeds, kind.name).name == "none"
        and getattr(feeds, kind.name).now() == sports.now()
        for kind in registry.FEED_KINDS
    )


def _with_probe(app: FastAPI) -> FastAPI:
    """Add a route that reads the feeds the way a later feature will."""

    @app.get("/test/feeds")
    def probe(feeds: FeedsDep) -> dict[str, Any]:
        return _status(feeds)

    return app


@pytest.fixture
def probe_client(make_app: AppFactory) -> Iterator[TestClient]:
    with TestClient(_with_probe(make_app(admin_emails=ADMIN_EMAIL))) as client:
        yield client


def test_the_flag_exists_and_is_off_by_default() -> None:
    assert FLAG == "data_feeds"
    spec = KNOWN_FLAGS[FLAG]
    assert spec.default is False
    assert spec.default_for(production=True) is False
    assert "P0.5" in spec.description and "unknown" in spec.description


def test_flag_off_gives_unknown_feeds_and_on_gives_fixtures(probe_client: TestClient) -> None:
    assert probe_client.get("/test/feeds").json() == NOTHING
    admin = admin_headers(probe_client)
    assert probe_client.get("/test/feeds").json() == NOTHING
    set_flag(probe_client, admin, FLAG, True)
    assert probe_client.get("/test/feeds").json() == FIXTURES
    set_flag(probe_client, admin, FLAG, False)
    assert probe_client.get("/test/feeds").json() == NOTHING


def test_a_script_gets_its_feeds_through_the_same_flag(make_app: AppFactory) -> None:
    """``feeds_for`` is the entry point of a worker script: off means unknown there too."""
    app = make_app()
    with TestClient(app):
        settings, sports = app.state.settings, app.state.provider
        with app.state.session_factory() as db:
            off = feeds_for(db, settings, sports)
            assert knows_nothing(off, sports)
            assert _status(off) == NOTHING
            flags.set_flag(db, FLAG, True)
            db.commit()
            assert _status(feeds_for(db, settings, sports)) == FIXTURES
            flags.set_flag(db, FLAG, False)
            db.commit()
            assert knows_nothing(feeds_for(db, settings, sports), sports)


def test_flag_off_builds_no_fixture(make_app: AppFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[object] = []
    real = registry._build_feeds

    def counting(*arguments: Any) -> DataFeeds:
        built.append(arguments)
        return real(*arguments)

    monkeypatch.setattr(registry, "_build_feeds", counting)
    app = make_app()
    with TestClient(app), app.state.session_factory() as db:
        feeds_for(db, app.state.settings, app.state.provider)
        assert built == []
        flags.set_flag(db, FLAG, True)
        db.commit()
        feeds_for(db, app.state.settings, app.state.provider)
        assert len(built) == 1


def test_only_the_synthetic_sports_provider_gets_fixture_feeds(make_app: AppFactory) -> None:
    """Flag on, but the sports data is not the synthetic generator (the replay preview
    holds real names and has no in-play data): still unknown."""

    class NotSynthetic:
        name = "replay"
        data_mode = "replay"

        def now(self) -> Any:
            return ControlledProvider().now()

    app = make_app()
    with TestClient(app):
        settings = app.state.settings
        with app.state.session_factory() as db:
            flags.set_flag(db, FLAG, True)
            db.commit()
            not_synthetic = NotSynthetic()
            assert knows_nothing(feeds_for(db, settings, not_synthetic), not_synthetic)  # type: ignore[arg-type]
            replay = settings.model_copy(update={"data_provider": "replay"})
            assert knows_nothing(feeds_for(db, replay, app.state.provider), app.state.provider)
            # A subclass of the synthetic provider (the test double) counts as synthetic.
            assert _status(feeds_for(db, settings, ControlledProvider())) == FIXTURES


def test_turning_the_flag_on_changes_no_existing_response(probe_client: TestClient) -> None:
    """Nothing in this item reads a feed: on or off, the API answers the same."""
    paths = (
        "/v1/meta",
        "/v1/events",
        "/v1/events/evt_nba_20260315_1",
        "/v1/events/evt_nba_20260315_1/odds?market=moneyline",
        "/v1/players?league=nba",
        "/health",
    )
    admin = admin_headers(probe_client)
    before = {path: probe_client.get(path).json() for path in paths}
    assert all(body for body in before.values())
    set_flag(probe_client, admin, FLAG, True)
    assert {path: probe_client.get(path).json() for path in paths} == before
    assert probe_client.get("/v1/flags").json()["flags"][FLAG] is True


def test_the_application_adds_no_route_and_keeps_no_feed_on_its_state(app: FastAPI) -> None:
    assert not hasattr(app.state, "feeds")
    assert not [route for route in app.routes if "feed" in getattr(route, "path", "")]


# ------------------------------------------------------------- choke point
def _sources() -> list[Path]:
    roots = (API_ROOT / "src" / "oddvex_api", API_ROOT / "scripts")
    return sorted(path for root in roots for path in root.rglob("*.py"))


def _module_name(path: Path) -> str:
    if API_ROOT / "scripts" in path.parents:
        return f"scripts.{path.stem}"
    parts = path.relative_to(API_ROOT / "src").with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


FEEDS = "oddvex_api.providers.feeds"


def _reached(path: Path, module: str | None = None) -> set[str]:
    """Absolute names a module reaches statically: everything it imports (``from a import
    b`` gives ``a`` and ``a.b``) and every attribute chain on an imported name (``from a
    import b`` and then ``b.c.d`` gives ``a.b.c`` and ``a.b.c.d``). ``module`` is the
    module's dotted name, for a file outside ``src``."""
    module = module or _module_name(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
                if alias.asname:
                    bound[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    bound[top] = top
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.split(".")
                parent = parent[: len(parent) - (node.level - 1)]
                base = ".".join([*parent, base] if base else parent)
            found.add(base)
            for alias in node.names:
                found.add(f"{base}.{alias.name}")
                bound[alias.asname or alias.name] = f"{base}.{alias.name}"
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        chain: list[str] = []
        current: ast.expr = node
        while isinstance(current, ast.Attribute):
            chain.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name) and current.id in bound:
            found.add(".".join([bound[current.id], *reversed(chain)]))
    return found


def _closed(name: str, submodules: set[str]) -> bool:
    """Whether ``name`` reaches past the open part of the feeds package: a module of it
    that is not open, a private name of it, or a closed module through an open one (an
    attribute chain such as ``access.registry.fixture``)."""
    if not name.startswith(f"{FEEDS}."):
        return False
    first, *rest = name[len(FEEDS) + 1 :].split(".")

    def private(part: str) -> bool:
        return part.startswith("_") and not (part.startswith("__") and part.endswith("__"))

    if private(first):
        return True
    if first in submodules:
        if f"{FEEDS}.{first}" not in OPEN_MODULES:
            return True
        if rest and (private(rest[0]) or rest[0] in submodules):
            return True
    return False


def _submodules() -> set[str]:
    return {path.stem for path in PACKAGE.glob("*.py")} - {"__init__"}


def test_only_the_flag_check_hands_out_feeds() -> None:
    """Outside ``providers/feeds/`` nothing reaches the registry, a fixture, the unknown
    providers or the guard, whether by an import (any spelling, relative or absolute) or
    by an attribute chain on an imported name (``access.registry.fixture``). What may be
    used: the records, the interfaces, ``DataFeeds`` and ``access`` (``FeedsDep``,
    ``feeds_for``). A static scan: a name built at run time (``getattr`` with a computed
    string, ``importlib``) is not seen, and is a matter for review."""
    public = set(feeds_package.__all__)
    assert {"DataFeeds", "StateMarketEntry", "ExchangeProvider"} <= public
    assert not public & {"registry", "fixture", "unknown", "guard", "access"}
    submodules = _submodules()
    assert {"registry", "fixture", "unknown", "guard", "access", "bundle"} <= submodules
    # ``access`` holds the registry under a private name, so ``access.registry`` is not
    # even an attribute.
    assert not hasattr(access_module, "registry")
    assert {"FeedsDep", "feeds_for", "get_feeds", "FLAG"} <= set(vars(access_module))
    checked = 0
    for path in _sources():
        if PACKAGE in path.parents:
            continue
        checked += 1
        text = path.read_text(encoding="utf-8")
        for word in CLOSED_WORDS:
            assert word not in text, f"{path.relative_to(API_ROOT)} mentions {word!r}"
        for name in _reached(path):
            assert not _closed(name, submodules), f"{path.relative_to(API_ROOT)} reaches {name}"
    assert checked > 100


#: Ways of reaching a closed part of the package from a module outside it.
BYPASSES = (
    "from oddvex_api.providers.feeds import registry",
    "from oddvex_api.providers.feeds.registry import FEED_KINDS",
    "import oddvex_api.providers.feeds.fixture",
    "from .providers.feeds import unknown",
    "from .providers.feeds.guard import GuardedLineups",
    "from oddvex_api.providers.feeds import access\naccess.registry.fixture.FixtureVenueStatus(s)",
    "from oddvex_api.providers.feeds import access\naccess._registry._build_feeds(c, s)",
    "from oddvex_api.providers.feeds import access as a\ndef f():\n    return a._registry",
    "import oddvex_api.providers.feeds.access as a\nx = a.registry.FEED_KINDS",
    "from oddvex_api.providers import feeds\nfeeds.fixture.FixtureLineups(s)",
    "from .providers import feeds\nfeeds.guard.GuardedLineups(x)",
    "import oddvex_api\noddvex_api.providers.feeds.registry._unknown_feeds(s)",
)
#: What a consumer of the feeds writes; none of it is a bypass.
ALLOWED = (
    "from oddvex_api.providers.feeds.access import FeedsDep, feeds_for",
    "from oddvex_api.providers.feeds import StateMarketEntry\nStateMarketEntry.unknown('x', t)",
    "from oddvex_api.providers import feeds\nfeeds.StateMarketEntry.unknown('x', t)",
    "from oddvex_api.providers.feeds import access\n"
    "access.feeds_for(db, c, s).state_catalog.get_market_status('NJ', 'nba', 'points')",
    "from .providers.feeds.common import US_STATE_CODES, normalize_state",
)


@pytest.mark.parametrize("source", BYPASSES)
def test_the_scan_sees_each_way_past_the_flag(source: str, tmp_path: Path) -> None:
    """The scan above, run on a module holding one bypass, flags it."""
    probe = tmp_path / "zz_scan_probe.py"
    probe.write_text(source + "\n", encoding="utf-8")
    reached = _reached(probe, module="oddvex_api.zz_scan_probe")
    assert any(_closed(name, _submodules()) for name in reached), sorted(reached)


@pytest.mark.parametrize("source", ALLOWED)
def test_the_scan_allows_what_a_consumer_writes(source: str, tmp_path: Path) -> None:
    probe = tmp_path / "zz_scan_probe.py"
    probe.write_text(source + "\n", encoding="utf-8")
    reached = _reached(probe, module="oddvex_api.zz_scan_probe")
    assert not [name for name in reached if _closed(name, _submodules())]


def test_feeds_import_no_network_client_and_nothing_of_the_archive() -> None:
    """Hard rule 5 and the stop list: nothing in the package can read a web page or a
    private endpoint, because nothing in it can open a connection."""
    banned = ("httpx", "requests", "urllib", "socket", "aiohttp", "http", "ssl", "subprocess")
    modules = sorted(PACKAGE.glob("*.py"))
    assert len(modules) >= 12
    for path in modules:
        for name in _reached(path):
            top = name.split(".")[0]
            assert top not in banned, f"{path.name} imports {name}"
            assert not name.startswith("oddvex_api.archive"), f"{path.name} imports {name}"
            if path.name != "access.py":
                assert not name.startswith("oddvex_api.flags"), f"{path.name} imports {name}"
                assert not name.startswith("oddvex_api.deps"), f"{path.name} imports {name}"
                assert not name.startswith("fastapi"), f"{path.name} imports {name}"
