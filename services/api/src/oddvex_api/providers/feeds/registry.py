"""The seven feed kinds and the one builder of a :class:`DataFeeds`. Private to the package.

Nothing outside ``providers/feeds/`` imports this module (a test fails if anything does).
``access.feeds_for`` calls :func:`_build_feeds` only once the ``data_feeds`` flag is on,
so the flag check is the only way to a feed with data.

Every provider handed out is inside the guard of its kind (``guard.py``): the fixture,
the provider that knows nothing, and any licensed provider added later.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..synthetic import SyntheticProvider
from . import fixture, guard, unknown
from .box_scores import BoxScoreProvider
from .bundle import DataFeeds
from .exchange import ExchangeProvider
from .house_rules import HouseRulesProvider
from .lineups import LineupNewsProvider
from .slip_reader import SlipReaderProvider
from .state_catalog import StateCatalogProvider
from .venue_status import VenueLegalStatusProvider

if TYPE_CHECKING:
    from ...config import Settings
    from ..base import SportsDataProvider


@dataclass(frozen=True)
class FeedKind:
    #: The field of :class:`DataFeeds` that holds this feed.
    name: str
    protocol: type[Any]
    #: The synthetic fixture provider, built on the synthetic sports provider.
    fixture: Callable[[SyntheticProvider], Any]
    #: The provider that knows nothing; takes an optional clock.
    unknown: Callable[..., Any]
    #: The guard class every provider of this kind is handed out in.
    guard: type[Any]


FEED_KINDS: tuple[FeedKind, ...] = (
    FeedKind(
        "lineups",
        LineupNewsProvider,
        fixture.FixtureLineups,
        unknown.UnknownLineups,
        guard.GuardedLineups,
    ),
    FeedKind(
        "box_scores",
        BoxScoreProvider,
        fixture.FixtureBoxScores,
        unknown.UnknownBoxScores,
        guard.GuardedBoxScores,
    ),
    FeedKind(
        "house_rules",
        HouseRulesProvider,
        fixture.FixtureHouseRules,
        unknown.UnknownHouseRules,
        guard.GuardedHouseRules,
    ),
    FeedKind(
        "state_catalog",
        StateCatalogProvider,
        fixture.FixtureStateCatalog,
        unknown.UnknownStateCatalog,
        guard.GuardedStateCatalog,
    ),
    FeedKind(
        "exchange",
        ExchangeProvider,
        fixture.FixtureExchange,
        unknown.UnknownExchange,
        guard.GuardedExchange,
    ),
    FeedKind(
        "venue_status",
        VenueLegalStatusProvider,
        fixture.FixtureVenueStatus,
        unknown.UnknownVenueStatus,
        guard.GuardedVenueStatus,
    ),
    FeedKind(
        "slip_reader",
        SlipReaderProvider,
        fixture.FixtureSlipReader,
        unknown.UnknownSlipReader,
        guard.GuardedSlipReader,
    ),
)


def _unknown_feeds(sports: SportsDataProvider) -> DataFeeds:
    """The feeds that know nothing, on the sports provider's clock: what every consumer
    gets while the flag is off, and whenever no source is connected for the sports data
    the application runs on."""
    return DataFeeds(**{kind.name: kind.guard(kind.unknown(sports.now)) for kind in FEED_KINDS})


def _build_feeds(settings: Settings, sports: SportsDataProvider) -> DataFeeds:
    """The feeds for the sports data the application runs on. Called only by
    ``access.feeds_for`` once the flag is on.

    The synthetic fixtures need the synthetic schedule: they answer about its fictional
    events, teams, players and books. The replay preview holds a real past season with
    real names and no in-play data, and no licensed source is connected for any of the
    seven feeds (OQ-02, OQ-40, OQ-51), so it gets the feeds that know nothing.
    """
    if settings.data_provider != "synthetic" or not isinstance(sports, SyntheticProvider):
        return _unknown_feeds(sports)
    return DataFeeds(**{kind.name: kind.guard(kind.fixture(sports)) for kind in FEED_KINDS})
