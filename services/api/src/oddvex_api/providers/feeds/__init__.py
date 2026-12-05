"""Data feeds (P0.5): seven read-only provider interfaces beside ``SportsDataProvider``.

Lineups and news, live box scores, sportsbook house rules, state market catalogs (with
sportsbook licensing by state), exchange contract prices and fees, venue legal status
by state, and (F01) the text of a bet slip image. Each interface is a ``Protocol``; each
record carries its provenance (``provider``, ``provider_id``, ``fetched_at``), its source
and its as-of time, and each interface says what "unknown" looks like.

What code outside this package may use: the records, the interfaces and
:class:`DataFeeds` from here, and ``access`` (``FeedsDep`` for a route, ``feeds_for``
for a script), which is the only way to obtain a ``DataFeeds``. It answers "unknown" to
everything while the ``data_feeds`` flag is off. The builder, the fixtures, the unknown
providers and the guard are private to the package; a test fails if anything outside it
imports them.

This module imports no flag code, so the records can be imported from anywhere without a
cycle (``flags.service`` imports ``deps``, which imports ``providers``).
"""

from .box_scores import BoxScore, BoxScoreProvider, BoxScoreStatus, PlayerStatLine
from .bundle import DataFeeds
from .common import (
    MAX_BOX_SCORE_PLAYERS,
    MAX_CONTRACTS,
    MAX_PLAYER_STATS,
    MAX_RULES,
    MAX_STATE_MARKETS,
    MAX_STATUS_RECORDS,
    MAX_VENUES,
    US_STATE_CODES,
    FeedContractError,
    FeedProvider,
    FeedRecord,
    clean_key,
    normalize_state,
)
from .exchange import (
    ContractMatch,
    ContractQuote,
    ContractStatus,
    ExchangeContract,
    ExchangeProvider,
    ExchangeVenue,
    FeeFormula,
    FeeRounding,
    FeeSchedule,
)
from .house_rules import HouseRule, HouseRulesProvider, RuleTopic, RuleTreatment, RuleVerification
from .lineups import LineupKind, LineupNewsProvider, LineupStatus, LineupValue
from .slip_reader import (
    MAX_SLIP_IMAGE_BYTES,
    MAX_SLIP_LINE_CHARS,
    MAX_SLIP_LINES,
    SLIP_MEDIA_TYPES,
    SlipMediaType,
    SlipReaderProvider,
    SlipReading,
)
from .state_catalog import (
    BookLicence,
    MarketApproval,
    StateBookEntry,
    StateCatalogProvider,
    StateMarketEntry,
)
from .venue_status import VenueLegalStatusProvider, VenueStateStatus, VenueStatus

__all__ = [
    "MAX_BOX_SCORE_PLAYERS",
    "MAX_CONTRACTS",
    "MAX_PLAYER_STATS",
    "MAX_RULES",
    "MAX_SLIP_IMAGE_BYTES",
    "MAX_SLIP_LINES",
    "MAX_SLIP_LINE_CHARS",
    "MAX_STATE_MARKETS",
    "MAX_STATUS_RECORDS",
    "MAX_VENUES",
    "SLIP_MEDIA_TYPES",
    "US_STATE_CODES",
    "BookLicence",
    "BoxScore",
    "BoxScoreProvider",
    "BoxScoreStatus",
    "ContractMatch",
    "ContractQuote",
    "ContractStatus",
    "DataFeeds",
    "ExchangeContract",
    "ExchangeProvider",
    "ExchangeVenue",
    "FeeFormula",
    "FeeRounding",
    "FeeSchedule",
    "FeedContractError",
    "FeedProvider",
    "FeedRecord",
    "HouseRule",
    "HouseRulesProvider",
    "LineupKind",
    "LineupNewsProvider",
    "LineupStatus",
    "LineupValue",
    "MarketApproval",
    "PlayerStatLine",
    "RuleTopic",
    "RuleTreatment",
    "RuleVerification",
    "SlipMediaType",
    "SlipReaderProvider",
    "SlipReading",
    "StateBookEntry",
    "StateCatalogProvider",
    "StateMarketEntry",
    "VenueLegalStatusProvider",
    "VenueStateStatus",
    "VenueStatus",
    "clean_key",
    "normalize_state",
]
