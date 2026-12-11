"""The hand-worked world of the Leak Report tests (F03). Synthetic only.

Built on ``archive_support``: the seeded :class:`ControlledProvider` at ``T0`` (Saturday
2026-03-14 19:30 UTC, ISO week 2026-W11), its fictional sportsbooks and hand-written
quotes, captured at :data:`LEAK_SCHEDULE`. The world runs on the provider as it is and on
:class:`KeyedProvider`, whose sportsbook ids differ from their keys (``sb_<key>``), so a
build that passes keys where provider ids belong prices nothing.

Captures (seconds after T0): 0 (19:30), 360 (19:36), 1860 (20:01, the MLB game at 20:00
is live), 5100 (20:55, the NHL game's last pregame capture, 300 s before its 21:00
start: its close), 5520 (21:02, the NHL game live). The MLB game's last pregame capture is
19:36, 1,440 s before its start, so it has no accepted close (``close_not_captured``).

Every expected figure in ``test_leak_report.py`` is worked by hand from these tables.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from sqlalchemy.orm import Session

from oddvex_api.archive.capture import capture_pass
from oddvex_api.db import Bet, BetLeg, User, new_id
from oddvex_api.providers import OddsSnapshot, Sportsbook

from .archive_support import LIVE, OTHER_PREGAME, PREGAME, PREGAME_2, T0
from .fakes import ControlledProvider, moneyline, spread, total

LEAK_SCHEDULE = (0, 360, 1860, 5100, 5520)

#: Per capture offset: the NHL game's markets. ``oldmill`` is stale (1,000 s old) and
#: ``kestrel`` suspended, each with the highest price on purpose.
NHL_QUOTES: dict[int, dict[str, list[Any]]] = {
    0: {
        "moneyline": [
            ("northline", "open", 30, moneyline(-120, 100)),
            ("cardinal", "open", 30, moneyline(-110, -105)),
            ("summit", "open", 30, moneyline(-125, 105)),
            ("oldmill", "open", 1000, moneyline(-105, 130)),
            ("kestrel", "suspended", 30, moneyline(-102, 120)),
        ],
        "spread": [
            ("northline", "open", 30, spread(-1.5, 150, -180)),
            ("cardinal", "open", 30, spread(-1.5, 160, -190)),
            ("summit", "open", 30, spread(-1.5, 155, -185)),
        ],
        "total": [
            ("northline", "open", 30, total(5.5, -110, -110)),
            ("summit", "open", 30, total(5.5, -105, -115)),
            ("cardinal", "open", 30, total(6.0, -120, 100)),
        ],
    },
    360: {
        "moneyline": [
            ("northline", "open", 20, moneyline(-115, -105)),
            ("cardinal", "open", 20, moneyline(-118, 100)),
            ("summit", "open", 20, moneyline(-120, 100)),
        ],
        "spread": [
            ("northline", "open", 20, spread(-1.5, 145, -175)),
            ("cardinal", "open", 20, spread(-1.5, 140, -170)),
            ("summit", "open", 20, spread(-1.5, 150, -180)),
            ("blueharbor", "open", 20, spread(-2.5, 210, -260)),
        ],
        "total": [
            ("northline", "open", 20, total(5.5, -112, -108)),
            ("summit", "open", 20, total(5.5, -108, -112)),
            ("cardinal", "open", 20, total(6.0, -120, 100)),
        ],
    },
    1860: {
        "moneyline": [
            ("northline", "open", 20, moneyline(-125, 105)),
            ("summit", "open", 20, moneyline(-122, 102)),
        ],
        "spread": [
            ("northline", "open", 20, spread(-1.5, 140, -170)),
            ("summit", "open", 20, spread(-1.5, 145, -175)),
        ],
        "total": [
            ("northline", "open", 20, total(5.5, -110, -110)),
            ("cardinal", "open", 20, total(6.0, -115, -105)),
        ],
    },
    5100: {
        "moneyline": [
            ("northline", "open", 30, moneyline(-135, 115)),
            ("cardinal", "open", 30, moneyline(-125, 105)),
            ("summit", "open", 30, moneyline(-130, 110)),
        ],
        "spread": [
            ("northline", "open", 30, spread(-1.5, 135, -165)),
            ("summit", "open", 30, spread(-1.5, 140, -170)),
            ("cardinal", "open", 30, spread(-1.5, 150, -180)),
        ],
        "total": [
            ("northline", "open", 30, total(5.5, -115, -105)),
            ("summit", "open", 30, total(5.5, -110, -110)),
            ("cardinal", "open", 30, total(6.0, -110, -110)),
        ],
    },
    5520: {
        "moneyline": [
            ("northline", "open", 10, moneyline(-160, 135)),
            ("summit", "open", 10, moneyline(-155, 130)),
        ],
        "spread": [("northline", "open", 10, spread(-1.5, 120, -145))],
        "total": [("northline", "open", 10, total(5.5, -120, 100))],
    },
}
#: The MLB game (20:00): moneyline only; live quotes from 20:01.
MLB_QUOTES: dict[int, list[Any]] = {
    0: [
        ("northline", "open", 30, moneyline(-150, 130)),
        ("summit", "open", 30, moneyline(-145, 125)),
    ],
    360: [
        ("northline", "open", 20, moneyline(-155, 135)),
        ("summit", "open", 20, moneyline(-140, 120)),
    ],
    1860: [("northline", "open", 10, moneyline(-170, 150))],
    5100: [("northline", "open", 10, moneyline(-200, 170))],
    5520: [("northline", "open", 10, moneyline(-210, 175))],
}
#: The NBA game, in play at T0: quotes 10 s old at every capture.
NBA_QUOTES: dict[int, list[Any]] = {
    offset: [
        ("northline", "open", 10, moneyline(-130, 110)),
        ("summit", "open", 10, moneyline(-135, 115)),
    ]
    for offset in LEAK_SCHEDULE
}
#: The next day's NHL game: the same quotes at every capture.
NEXT_DAY_QUOTES = [
    ("northline", "open", 30, moneyline(-140, 120)),
    ("summit", "open", 30, moneyline(-135, 115)),
]


class KeyedProvider(ControlledProvider):
    """The controlled provider with sportsbook ids that are not their keys: ``sb_<key>``.
    Keys and names are unchanged."""

    def list_sportsbooks(self) -> list[Sportsbook]:
        return [b.model_copy(update={"id": f"sb_{b.id}"}) for b in super().list_sportsbooks()]

    def get_odds(self, event_id: str, market: str) -> list[OddsSnapshot]:
        return [
            s.model_copy(update={"sportsbook_id": f"sb_{s.sportsbook_id}"})
            for s in super().get_odds(event_id, market)
        ]


def set_leak_quotes(provider: ControlledProvider, offset: int) -> None:
    for market, quotes in NHL_QUOTES[offset].items():
        provider.set_odds(PREGAME, market, quotes)
    provider.set_odds(PREGAME_2, "moneyline", MLB_QUOTES[offset])
    provider.set_odds(LIVE, "moneyline", NBA_QUOTES[offset])
    provider.set_odds(OTHER_PREGAME, "moneyline", NEXT_DAY_QUOTES)


def capture_at(app: FastAPI, provider: ControlledProvider, offset: int, quotes: int) -> None:
    """One capture ``offset`` seconds after T0, with the quote tables of offset ``quotes``."""
    set_leak_quotes(provider, quotes)
    provider.current = T0 + timedelta(seconds=offset)
    report = capture_pass(app.state.engine, provider, app.state.settings, force=True)
    assert report.odds is not None and report.odds.status == "ok", report


def capture_leak_world(app: FastAPI, provider: ControlledProvider) -> None:
    """Every capture of :data:`LEAK_SCHEDULE`, with its quotes."""
    for offset in LEAK_SCHEDULE:
        capture_at(app, provider, offset, offset)


#: The clock of the report requests: after every capture, still in week 2026-W11.
REPORT_NOW = T0 + timedelta(seconds=6000)  # 21:10
#: A game the archive never captured, on 2026-03-08 (week 2026-W10).
UNCAPTURED = "evt_nhl_20260308_0"
W10_PLACED = datetime(2026, 3, 8, 18, 0, tzinfo=UTC)


@dataclass(frozen=True)
class LeakBet:
    name: str
    seconds: int | None  # after T0; None: placed at W10_PLACED
    bet_type: str
    legs: list[dict[str, Any]]
    stake: str
    price: str
    status: str
    result: str | None
    profit: str | None
    sportsbook: str = "northline"


def _ml(event_id: str, outcome_key: str = "home", **extra: Any) -> dict[str, Any]:
    return {"event_id": event_id, "market": "moneyline", "outcome_key": outcome_key, **extra}


#: The fixture account's bets (section 6 of the design note).
LEAK_BETS: list[LeakBet] = [
    LeakBet("B1", 100, "straight", [_ml(PREGAME)], "50.00", "1.800000", "settled", "won", "40.00"),
    LeakBet(
        "B2",
        400,
        "straight",
        [{"event_id": PREGAME, "market": "spread", "outcome_key": "home", "line": "-1.5"}],
        "20.00",
        "2.600000",
        "settled",
        "lost",
        "-20.00",
        "summit",
    ),
    LeakBet(
        "B3",
        400,
        "straight",
        [{"event_id": PREGAME, "market": "total", "outcome_key": "over", "line": "6.0"}],
        "10.00",
        "1.800000",
        "settled",
        "lost",
        "-10.00",
    ),
    LeakBet("B4", 5160, "straight", [_ml(PREGAME)], "10.00", "1.740741", "pending", None, None),
    LeakBet(
        "B5",
        100,
        "parlay",
        [_ml(PREGAME), _ml(PREGAME_2)],
        "10.00",
        "3.000000",
        "settled",
        "lost",
        "-10.00",
    ),
    LeakBet("B6", 3000, "straight", [_ml(PREGAME)], "10.00", "1.909091", "pending", None, None),
    LeakBet("B7", 300, "straight", [_ml(LIVE)], "10.00", "1.909091", "settled", "won", "9.09"),
    LeakBet(
        "B8",
        200,
        "straight",
        [{"event_id": None, "market": "player_points", "outcome_key": "over", "line": "24.5"}],
        "10.00",
        "1.909091",
        "settled",
        "lost",
        "-10.00",
    ),
    LeakBet(
        "B9",
        100,
        "straight",
        [_ml(PREGAME, "away")],
        "10.00",
        "2.000000",
        "settled",
        "void",
        "0.00",
    ),
    LeakBet(
        "B10", 100, "straight", [_ml(PREGAME_2)], "20.00", "1.666667", "settled", "won", "13.33"
    ),
    LeakBet(
        "B11", 100, "straight", [_ml(OTHER_PREGAME)], "10.00", "1.714286", "pending", None, None
    ),
    LeakBet(
        "B12", None, "straight", [_ml(UNCAPTURED)], "10.00", "1.909091", "settled", "won", "9.09"
    ),
]


def add_leak_bets(db: Session, user_id: str, bets: list[LeakBet] = LEAK_BETS) -> dict[str, str]:
    """Write the bets for ``user_id``; returns fixture name -> bet id."""
    ids: dict[str, str] = {}
    for spec in bets:
        placed_at = W10_PLACED if spec.seconds is None else T0 + timedelta(seconds=spec.seconds)
        bet = Bet(
            id=new_id(),
            user_id=user_id,
            bet_type=spec.bet_type,
            status=spec.status,
            result=spec.result,
            sportsbook=spec.sportsbook.title(),
            sportsbook_key=spec.sportsbook,
            stake=Decimal(spec.stake),
            odds_decimal=Decimal(spec.price),
            profit=None if spec.profit is None else Decimal(spec.profit),
            placed_at=placed_at,
            settled_at=None if spec.status == "pending" else T0 + timedelta(hours=3),
        )
        for position, leg in enumerate(spec.legs):
            bet.legs.append(
                BetLeg(
                    position=position,
                    selection=f"{spec.name} {leg.get('outcome_key')}",
                    event_label=f"{spec.name} event",
                    market=leg["market"],
                    event_id=leg.get("event_id"),
                    outcome_key=leg.get("outcome_key"),
                    line=None if leg.get("line") is None else Decimal(leg["line"]),
                    odds_decimal=Decimal(spec.price),
                )
            )
        db.add(bet)
        ids[spec.name] = bet.id
    db.flush()
    return ids


def user_id_of(db: Session, email: str) -> str:
    from sqlalchemy import select

    found = db.scalar(select(User.id).where(User.email == email))
    assert found is not None
    return found


__all__ = [
    "LEAK_BETS",
    "LEAK_SCHEDULE",
    "REPORT_NOW",
    "UNCAPTURED",
    "KeyedProvider",
    "LeakBet",
    "add_leak_bets",
    "capture_at",
    "capture_leak_world",
    "set_leak_quotes",
    "user_id_of",
]
