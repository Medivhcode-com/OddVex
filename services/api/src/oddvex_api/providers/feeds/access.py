"""The only way to obtain the data feeds: through the ``data_feeds`` flag.

- A route depends on ``FeedsDep``.
- A worker script calls ``feeds_for(session, settings, sports)``.

Both check the flag on every call. While it is off (the default) both give the feeds that
know nothing, and no fixture is built: every list is empty, every single lookup is
``None`` and every state-dependent lookup is ``unknown``. A feature built on a feed then
hides its state-dependent content and says it cannot price, whatever its own flag says.

The registry is imported under a private name, so ``access.registry`` is not an attribute
a caller could reach the builder through.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from ...config import Settings
from ...deps import DbDep, ProviderDep, SettingsDep
from ...flags import service as flags
from ..base import SportsDataProvider
from . import registry as _registry
from .bundle import DataFeeds

FLAG = "data_feeds"


def feeds_for(session: Session, settings: Settings, sports: SportsDataProvider) -> DataFeeds:
    """The feeds a consumer may read now: the fixtures (synthetic sports data only) while
    the flag is on, else the feeds that know nothing."""
    if not flags.is_enabled(session, FLAG, settings):
        return _registry._unknown_feeds(sports)
    return _registry._build_feeds(settings, sports)


def get_feeds(db: DbDep, settings: SettingsDep, sports: ProviderDep) -> DataFeeds:
    return feeds_for(db, settings, sports)


FeedsDep = Annotated[DataFeeds, Depends(get_feeds)]
