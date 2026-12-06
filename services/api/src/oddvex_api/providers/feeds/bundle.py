"""The seven feeds as one value. Only ``access.py`` hands one out."""

from __future__ import annotations

from dataclasses import dataclass

from .box_scores import BoxScoreProvider
from .exchange import ExchangeProvider
from .house_rules import HouseRulesProvider
from .lineups import LineupNewsProvider
from .slip_reader import SlipReaderProvider
from .state_catalog import StateCatalogProvider
from .venue_status import VenueLegalStatusProvider


@dataclass(frozen=True)
class DataFeeds:
    """One provider per feed. A consumer receives this from ``access.FeedsDep`` (a route)
    or ``access.feeds_for`` (a script) and from nowhere else."""

    lineups: LineupNewsProvider
    box_scores: BoxScoreProvider
    house_rules: HouseRulesProvider
    state_catalog: StateCatalogProvider
    exchange: ExchangeProvider
    venue_status: VenueLegalStatusProvider
    slip_reader: SlipReaderProvider
