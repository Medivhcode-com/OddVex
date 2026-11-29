"""P0.2: the value screen with provenance on a provider whose clock moves while it runs.

On the preview the provider reads the wall clock at every call, so an event can turn live,
a book can requote or a quote can cross its staleness threshold between two reads of one
request. The screen with provenance must read the provider once, like the screen without
it, so such a change can only change which rows are shown, never refuse the request.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from oddvex_api.board import Board
from oddvex_api.cache import InMemoryTTLCache
from oddvex_api.config import Settings
from oddvex_api.provenance.collector import NO_PROVENANCE, Collector, Provenance
from oddvex_api.providers import SyntheticProvider

from .conftest import AppFactory
from .provenance_support import LATER_NOW, SEED, carriers_of, failing_paths, set_flag_on

#: Starts at which, in this seed, an event of the screen turns live while the request runs.
_STARTS = [
    datetime(2026, 3, 14, 20, 0, tzinfo=UTC),
    datetime(2026, 3, 15, 1, 0, tzinfo=UTC),
]
_BEFORE_MS = (100, 200, 300)


class _MovingClock:
    """A clock that moves 1 ms each time the provider reads it, as a wall clock does while
    a request runs (a value screen makes several hundred provider reads)."""

    def __init__(self) -> None:
        self.start = datetime(2026, 3, 14, 18, 0, tzinfo=UTC)
        self.reads = 0

    def set(self, start: datetime) -> None:
        self.start, self.reads = start, 0

    def __call__(self) -> datetime:
        self.reads += 1
        return self.start + timedelta(milliseconds=self.reads)


def test_value_screen_with_provenance_answers_across_an_event_start(
    make_app: AppFactory,
) -> None:
    """Sent 100 to 300 ms before an event's start time, with the provider clock moving
    during the request, ``GET /v1/value?provenance=true`` answers 200 and each of its
    numbers reproduces from its provenance, as without the parameter."""
    clock = _MovingClock()
    app = make_app(provider=SyntheticProvider(seed=SEED, clock=clock))
    outcomes: Counter[int] = Counter()
    shown = 0
    with TestClient(app) as client:
        set_flag_on(client)
        set_flag_on(client, "value_screen")
        doc = client.app.openapi()  # type: ignore[attr-defined]
        for start in _STARTS:
            for before in _BEFORE_MS:
                clock.set(start - timedelta(milliseconds=before))
                answered = client.get("/v1/value", params={"limit": 200, "provenance": "true"})
                outcomes[answered.status_code] += 1
                assert answered.status_code == 200, (start, before, answered.text[:300])
                body = answered.json()
                shown += len(body["rows"])
                for carrier in carriers_of(doc, "value", "list_value", body):
                    assert failing_paths(doc, carrier) == set(), (start, before, carrier.where)
    assert outcomes == {200: len(_STARTS) * len(_BEFORE_MS)}
    assert shown > 0, "the requests return rows"


def _counting(provider: SyntheticProvider) -> Counter[tuple[Any, ...]]:
    """Count the provider reads the value screen makes (on the instance only), by call
    and arguments."""
    calls: Counter[tuple[Any, ...]] = Counter()
    for name in ("list_events", "get_odds"):
        method: Callable[..., Any] = getattr(provider, name)

        def counted(*args: Any, _name: str = name, _method: Any = method, **kw: Any) -> Any:
            calls[(_name, *args, *kw.values())] += 1
            return _method(*args, **kw)

        setattr(provider, name, counted)
    return calls


def test_value_screen_with_provenance_reads_the_provider_as_often_as_without() -> None:
    """The class of the defect: a provenance path that reads the provider a second time
    can see a different provider state from the first. With a cold cache the screen with
    provenance makes exactly the provider reads of the screen without it, and the rows
    it returns are the rows without it."""
    settings = Settings(_env_file=None, env="test")  # type: ignore[call-arg]
    now = LATER_NOW  # a clock with value rows of several events
    reads: dict[str, Counter[tuple[Any, ...]]] = {}
    rows: dict[str, list[dict[str, Any]]] = {}
    for mode in ("plain", "provenance"):
        provider = SyntheticProvider(seed=SEED, clock=lambda: now)
        calls = _counting(provider)
        prov: Provenance = Collector(now=now) if mode == "provenance" else NO_PROVENANCE
        board = Board(provider, settings, InMemoryTTLCache(), prov)
        screen = board.value_screen(None, None, 0.0, 200)
        # The embedded event summary's moneyline is its own read, the same in both modes.
        reads[mode] = Counter(
            {k: n for k, n in calls.items() if k[0] == "list_events" or k[2] != "moneyline"}
        )
        rows[mode] = [
            row.model_dump(mode="json", exclude={"provenance": True, "event": {"provenance"}})
            for row in screen.rows
        ]
    assert len(rows["plain"]) >= 2, "the fixture has value rows"
    assert reads["provenance"] == reads["plain"]
    assert max(reads["provenance"].values()) == 1
    assert rows["provenance"] == rows["plain"]
