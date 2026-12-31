from __future__ import annotations

from .base import SyncProvider
from .mock import MockSyncProvider

#: ``Bet.external_provider`` of a bet from the CSV import (``bettags/csvio.py``).
RESERVED_KEY = "csv"


class SyncRegistry:
    def __init__(self, providers: list[SyncProvider]) -> None:
        # "csv" marks bets brought in by the tracker's CSV import (bet tags, F15): a sync
        # provider with that key would be confused with them.
        if any(p.info.key == RESERVED_KEY for p in providers):
            raise ValueError(f"the sync provider key {RESERVED_KEY!r} is reserved")
        self._providers = {p.info.key: p for p in providers}

    def list(self) -> list[SyncProvider]:
        return list(self._providers.values())

    def get(self, key: str) -> SyncProvider | None:
        return self._providers.get(key)


def default_registry() -> SyncRegistry:
    return SyncRegistry([MockSyncProvider()])
