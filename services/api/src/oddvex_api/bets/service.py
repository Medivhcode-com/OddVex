"""Bet tracker domain logic. All arithmetic is delegated to :mod:`oddvex_api.quant`.

Every number a bet response shows comes from a registered method (``provenance/methods.py``)
run through the response's carrier; the three stored numbers (price from the legs, payout,
profit) are written by registered methods together with their record (P0.2).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..db import Bet, BetLeg, utcnow
from ..dollar_view.view import DOLLARS_OFF, DollarView
from ..errors import ApiError
from ..provenance import codecs, registry
from ..provenance.collector import NO_PROVENANCE, Calc, Provenance
from ..provenance.records import NO_RECORD, Recorder
from ..providers import Event, SportsDataProvider
from ..quant import (
    GRADEABLE_MARKETS,
    QuantError,
    grade_leg,
    is_gradeable,
    valid_outcome_keys,
)
from ..quant.tracker_bets import SUMMARY_GROUPS, SUMMARY_OUTPUTS
from ..schemas import PriceOut, dollars_out
from .schemas import (
    BetCreate,
    BetLegIn,
    BetLegOut,
    BetOut,
    BetSettleRequest,
    BetSummaryOut,
    BetTotalsOut,
    BetUpdate,
    BreakdownRowOut,
    LegResultIn,
    TimelinePointOut,
    _check_leg_count,
)
from .storage import (
    _too_long,
    check_money_fits,
    check_payout_fits,
    shown_odds,
    stored_odds,
    stored_stake,
    user_odds,
)

#: Pending bets auto-settlement reads from the database at a time, and the most it settles
#: in one call. Both bound what one request holds in memory.
AUTO_SETTLE_BATCH = 100
AUTO_SETTLE_MAX_PER_CALL = 200
SUMMARY_NOTE = (
    "Totals and breakdowns cover settled bets only; void bets are excluded from staked. "
    "Past results do not predict future results."
)


def build_leg(data: BetLegIn, position: int) -> BetLeg:
    """A leg ready to store. Every price is rounded to its column and then checked
    (:mod:`.storage`), so a price the column cannot hold is a 422 here, before any write."""
    where = f"Leg {position + 1}"
    closing = (
        user_odds(data.closing_odds, data.odds_format, f"{where}: the closing price")
        if data.closing_odds is not None
        else None
    )
    closing_opposite = (
        user_odds(
            data.closing_opposite_odds,
            data.odds_format,
            f"{where}: the closing price of the other side",
        )
        if data.closing_opposite_odds is not None
        else None
    )
    return BetLeg(
        position=position,
        selection=data.selection.strip(),
        market=data.market.strip().lower(),
        league=data.league.strip().lower() if data.league else None,
        event_id=data.event_id,
        event_label=data.event_label,
        line=Decimal(str(data.line)) if data.line is not None else None,
        outcome_key=data.outcome_key,
        odds_decimal=user_odds(data.odds, data.odds_format, f"{where}: the price"),
        closing_odds_decimal=closing,
        closing_opposite_odds_decimal=closing_opposite,
    )


def _selection_error(code: str, message: str, index: int, **details: object) -> ApiError:
    return ApiError(422, code, f"Leg {index + 1}: {message}", details={"leg": index, **details})


def resolve_structured_legs(
    legs: Sequence[BetLegIn], provider: SportsDataProvider
) -> list[BetLegIn]:
    """Validate legs that carry a structured selection (``outcome_key``) against the provider.

    Legs without ``outcome_key`` are free text and pass through untouched, exactly as
    before structured legs existed. For a structured leg the event must exist and offer
    the market, the outcome must be valid for it (``draw`` only where the league has a
    3-way moneyline) and spread/total need a line. A missing ``league`` or
    ``event_label`` is filled in from the event.
    """
    three_way = {league.key: league.has_draw for league in provider.list_leagues()}
    resolved: list[BetLegIn] = []
    for index, leg in enumerate(legs):
        if leg.outcome_key is None:
            resolved.append(leg)
            continue
        market = leg.market.strip().lower()
        if market not in GRADEABLE_MARKETS:
            raise _selection_error(
                "invalid_selection",
                "outcome_key can only be used with the moneyline, spread or total market",
                index,
            )
        if not leg.event_id:
            raise _selection_error("invalid_selection", "outcome_key needs an event_id", index)
        event = provider.get_event(leg.event_id)
        if event is None:
            raise _selection_error("unknown_event", f"event '{leg.event_id}' was not found", index)
        if market not in event.markets:
            raise _selection_error(
                "market_not_available",
                f"market '{market}' is not offered for this event",
                index,
                available_markets=event.markets,
            )
        allowed = valid_outcome_keys(market, three_way.get(event.league, False))
        if leg.outcome_key not in allowed:
            raise _selection_error(
                "invalid_selection",
                f"outcome '{leg.outcome_key}' is not valid for {market} on this event",
                index,
                valid_outcome_keys=list(allowed),
            )
        if market != "moneyline" and leg.line is None:
            raise _selection_error("invalid_selection", f"a {market} selection needs a line", index)
        updates: dict[str, object] = {"market": market}
        if not leg.league:
            updates["league"] = event.league
        if not leg.event_label:
            home = provider.get_team(event.home_team_id)
            away = provider.get_team(event.away_team_id)
            if home is not None and away is not None:
                updates["event_label"] = f"{away.name} at {home.name}"
        resolved.append(leg.model_copy(update=updates))
    return resolved


def leg_gradeable(leg: BetLeg) -> bool:
    return bool(leg.event_id) and is_gradeable(leg.market, leg.outcome_key, leg.line)


def sport_of(legs: Sequence[BetLeg]) -> str:
    leagues = {leg.league for leg in legs if leg.league}
    if not leagues:
        return "unknown"
    if len(leagues) > 1 or any(not leg.league for leg in legs):
        return "multi"
    return next(iter(leagues))


def price_from_legs(
    legs: Iterable[BetLeg], record: Recorder
) -> tuple[Decimal, dict[str, Any] | None]:
    """The combined price of ``legs`` (``tracker.parlay_price``), rounded to the price
    column (422 if it cannot fit), and its record when ``record`` writes one."""
    try:
        outputs, written = record.run(
            "tracker.parlay_price", "pricing", {"legs": [str(leg.odds_decimal) for leg in legs]}
        )
    except QuantError as exc:
        raise _too_long("The combined price of the legs") from exc
    return stored_odds(Decimal(outputs["odds_decimal"]), "The combined price of the legs"), written


def product_of_legs(legs: Iterable[BetLeg]) -> Decimal:
    """The combined price of ``legs``, rounded to the price column (422 if it cannot fit)."""
    return price_from_legs(legs, NO_RECORD)[0]


def _apply_price(
    bet: Bet, override_odds: float | str | None, odds_format: str, *, record: Recorder
) -> None:
    if override_odds is not None:
        bet.odds_decimal, bet.price_record = (
            user_odds(override_odds, odds_format, "The price of the bet"),
            None,
        )
        bet.odds_source = "override"
    else:
        bet.odds_decimal, bet.price_record = price_from_legs(bet.legs, record)
        bet.odds_source = "legs"
    bet.sport = sport_of(bet.legs)


def check_storable(bet: Bet) -> None:
    """422 unless the stake, every leg price, the bet's price and the payout they imply
    all fit their columns. Run on the whole bet, so a change to one field is checked
    against the values the other fields already hold."""
    for index, leg in enumerate(bet.legs):
        stored_odds(leg.odds_decimal, f"Leg {index + 1}: the price")
    stored_odds(bet.odds_decimal, "The price of the bet")
    stored_stake(bet.stake)
    check_payout_fits(bet.stake, bet.odds_decimal)


def create_bet(user_id: str, data: BetCreate, *, record: Recorder) -> Bet:
    """Build a bet from a validated request. Nothing is written here; every value has
    been rounded to its column and checked when this returns."""
    bet = Bet(
        user_id=user_id,
        bet_type=data.bet_type,
        status="pending",
        sportsbook=data.sportsbook.strip(),
        stake=stored_stake(data.stake),
        notes=data.notes,
        placed_at=data.placed_at.astimezone(UTC) if data.placed_at else utcnow(),
        source="manual",
        client_request_id=data.client_request_id,
    )
    bet.legs = [build_leg(leg, i) for i, leg in enumerate(data.legs)]
    _apply_price(bet, data.odds, data.odds_format, record=record)
    check_storable(bet)
    return bet


def count_bets(db: Session, user_id: str) -> int:
    """How many bets the user has stored, manual and imported together."""
    return int(db.scalar(select(func.count()).select_from(Bet).where(Bet.user_id == user_id)) or 0)


def bet_limit_reached(max_bets: int) -> ApiError:
    return ApiError(
        409,
        "bet_limit_reached",
        f"An account holds at most {max_bets} bets. Delete some to add another.",
        details={"max_bets": max_bets},
    )


def find_by_client_request_id(db: Session, user_id: str, client_request_id: str) -> Bet | None:
    return db.scalar(
        select(Bet).where(Bet.user_id == user_id, Bet.client_request_id == client_request_id)
    )


def update_bet(bet: Bet, data: BetUpdate, *, record: Recorder) -> None:
    fields = data.model_fields_set
    structural = {"bet_type", "legs", "stake", "odds"} & fields
    if structural and bet.status != "pending":
        raise ApiError(
            409,
            "bet_already_settled",
            "Stake, legs, odds and bet type can only be changed while the bet is pending",
            details={"fields": sorted(structural)},
        )
    if "bet_type" in fields and data.bet_type is not None:
        bet.bet_type = data.bet_type
    if "legs" in fields and data.legs is not None:
        bet.legs = [build_leg(leg, i) for i, leg in enumerate(data.legs)]
    if structural:
        try:
            _check_leg_count(bet.bet_type, len(bet.legs))
        except ValueError as exc:
            raise ApiError(422, "validation_error", str(exc)) from exc
    if "stake" in fields and data.stake is not None:
        bet.stake = stored_stake(data.stake)
    if "odds" in fields or "legs" in fields:
        keep_override = bet.odds_source == "override" and "odds" not in fields
        if not keep_override:
            _apply_price(
                bet, data.odds if "odds" in fields else None, data.odds_format, record=record
            )
        bet.sport = sport_of(bet.legs)
    if structural:
        check_storable(bet)
    if "sportsbook" in fields and data.sportsbook is not None:
        bet.sportsbook = data.sportsbook.strip()
    if "placed_at" in fields and data.placed_at is not None:
        bet.placed_at = data.placed_at.astimezone(UTC)
    if "notes" in fields:
        bet.notes = data.notes
    if data.closing_odds:
        by_id = {leg.id: leg for leg in bet.legs}
        for item in data.closing_odds:
            leg = by_id.get(item.leg_id)
            if leg is None:
                raise ApiError(422, "unknown_leg", f"Leg '{item.leg_id}' is not part of this bet")
            leg.closing_odds_decimal = user_odds(
                item.closing_odds, item.odds_format, "The closing price"
            )
            leg.closing_opposite_odds_decimal = (
                user_odds(
                    item.closing_opposite_odds,
                    item.odds_format,
                    "The closing price of the other side",
                )
                if item.closing_opposite_odds is not None
                else None
            )
    bet.updated_at = utcnow()


def leg_state(result: str | None) -> str:
    """A leg's state as the settlement methods take it: its result, or ``pending`` while it
    has none. The settle writer records it and :func:`settle_record_holds` compares with
    it, so a record just written always describes the row it was written into."""
    return result or "pending"


def _single(
    record: Recorder, bet: Bet, result: str, cashout_amount: float | None = None
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    return record.run(
        "tracker.settle_single",
        "settlement",
        {
            "stake": str(bet.stake),
            "price": str(bet.odds_decimal),
            "result": result,
            "cashout_amount": (
                str(Decimal(str(cashout_amount))) if cashout_amount is not None else None
            ),
        },
    )


@dataclass(frozen=True, slots=True)
class Settlement:
    """A settlement worked out for one bet and not yet written to it (:func:`settle`)."""

    data: BetSettleRequest
    #: leg id -> the result the leg gets.
    staged: dict[str, str | None]
    outputs: dict[str, Any]
    written: dict[str, Any] | None


def work_out_settlement(bet: Bet, data: BetSettleRequest, *, record: Recorder) -> Settlement:
    """What :func:`settle` would write, computed without changing ``bet``.

    Raises exactly what :func:`settle` raises for the same request (``ApiError``,
    ``QuantError``), including the check that the payout and profit fit their columns.
    """
    by_id = {leg.id: leg for leg in bet.legs}
    for item in data.leg_results or []:
        if item.leg_id not in by_id:
            raise ApiError(422, "unknown_leg", f"Leg '{item.leg_id}' is not part of this bet")
    staged = {leg.id: leg.result for leg in bet.legs}
    for item in data.leg_results or []:
        staged[item.leg_id] = item.result

    result = data.result
    multi = len(bet.legs) > 1
    if data.leg_results and result != "cashout":
        leg_states = [leg_state(staged[leg.id]) for leg in bet.legs]
        if not multi:
            derived = leg_states[0]
            if result is not None and result != derived:
                raise ApiError(
                    422, "result_mismatch", f"Leg result '{derived}' conflicts with '{result}'"
                )
            settlement = _single(record, bet, derived)
        elif bet.odds_source == "legs":
            settlement = record.run(
                "tracker.settle_parlay",
                "settlement",
                {
                    "stake": str(bet.stake),
                    "legs": [
                        [str(leg.odds_decimal), state]
                        for leg, state in zip(bet.legs, leg_states, strict=True)
                    ],
                },
            )
            if result is not None and result != settlement[0]["result"]:
                raise ApiError(
                    422,
                    "result_mismatch",
                    f"Leg results settle the bet as '{settlement[0]['result']}', not '{result}'",
                )
        else:
            # The bet carries its own price, so only all-won / any-lost can be derived.
            if "lost" in leg_states:
                derived = "lost"
            elif all(state == "won" for state in leg_states):
                derived = "won"
            elif result is not None:
                derived = result
            else:
                raise ApiError(
                    422,
                    "result_required",
                    "This bet has its own price, so a bet-level result is required unless "
                    "every leg won or a leg lost",
                )
            if result is not None and result != derived:
                raise ApiError(
                    422, "result_mismatch", f"Leg results imply '{derived}', not '{result}'"
                )
            settlement = _single(record, bet, derived)
    else:
        if result is None:  # pragma: no cover - guarded by the request model
            raise ApiError(422, "result_required", "A result is required")
        settlement = _single(record, bet, result, data.cashout_amount)
        if result != "cashout":
            if not multi:
                staged[bet.legs[0].id] = result
            elif result == "won":
                staged = {leg.id: staged[leg.id] or "won" for leg in bet.legs}

    outputs, written = settlement
    # Checked before anything on the bet changes: the money columns must hold the result.
    check_money_fits(Decimal(outputs["payout"]))
    check_money_fits(Decimal(outputs["profit"]), "The profit")
    return Settlement(data, staged, outputs, written)


def settle(bet: Bet, data: BetSettleRequest, settled_by: str = "user", *, record: Recorder) -> None:
    """Grade a bet. Re-settling an already settled bet overwrites the earlier result.

    The one settlement path: manual settles and auto-settlement both end up here. The
    payout and profit are the outputs of ``tracker.settle_single`` or
    ``tracker.settle_parlay``, written in one assignment with their record (NULL while the
    flag is off).
    """
    write_settlement(bet, work_out_settlement(bet, data, record=record), settled_by)


def write_settlement(bet: Bet, worked: Settlement, settled_by: str) -> None:
    """Write a settlement :func:`work_out_settlement` returned for ``bet``."""
    data, staged, outputs, written = worked.data, worked.staged, worked.outputs, worked.written
    for leg in bet.legs:
        leg.result = staged[leg.id]
    bet.status = "settled"
    bet.settled_by = settled_by
    bet.result, bet.payout, bet.profit, bet.settle_record = (
        outputs["result"],
        Decimal(outputs["payout"]),
        Decimal(outputs["profit"]),
        written,
    )
    bet.settled_at = data.settled_at.astimezone(UTC) if data.settled_at else utcnow()
    bet.updated_at = utcnow()


# ------------------------------------------------------------ auto-settlement
def _auto_grade(
    bet: Bet, events: dict[str, Event | None], three_way: dict[str, bool]
) -> tuple[str | None, BetSettleRequest | None]:
    """Return ``(skip_reason, None)`` or ``(None, settle_request)`` for one pending bet."""
    if not bet.legs or not all(leg_gradeable(leg) for leg in bet.legs):
        return "not_gradeable", None
    leg_events = [events[leg.event_id] for leg in bet.legs if leg.event_id]
    if any(event is None for event in leg_events):
        return "event_unavailable", None
    if any(event is None or event.status != "final" or event.score is None for event in leg_events):
        return "event_not_final", None
    results: list[str] = []
    for leg, event in zip(bet.legs, leg_events, strict=True):
        assert event is not None and event.score is not None and leg.outcome_key is not None
        try:
            results.append(
                grade_leg(
                    leg.market,
                    leg.outcome_key,
                    leg.line,
                    event.score.home,
                    event.score.away,
                    three_way=three_way.get(event.league, False),
                )
            )
        except QuantError:
            return "not_gradeable", None
    request = BetSettleRequest(
        leg_results=[
            LegResultIn(leg_id=leg.id, result=result)  # type: ignore[arg-type]
            for leg, result in zip(bet.legs, results, strict=True)
        ]
    )
    if len(bet.legs) > 1 and bet.odds_source == "override" and "lost" not in results:
        # The bet has its own price. All legs won or all pushed is unambiguous; a mix of
        # wins and pushes needs the book's reduced price, which only the user knows.
        if all(result == "push" for result in results):
            request.result = "push"
        elif any(result == "push" for result in results):
            return "manual_result_required", None
    return None, request


def grade_pending(
    bet: Bet,
    provider: SportsDataProvider,
    events: dict[str, Event | None],
    three_way: dict[str, bool],
    *,
    record: Recorder,
) -> tuple[str, Settlement | None]:
    """Auto-settlement's decision for one pending bet, worked out without changing it.

    ``("ready_to_grade", settlement)`` when :func:`auto_settle` settles the bet (it then
    writes ``settlement``), otherwise ``(reason, None)`` with the reason it reports the bet
    as skipped: ``not_gradeable``, ``event_unavailable``, ``event_not_final`` or
    ``manual_result_required`` (also when working out the settlement fails, for example
    a payout too large for its column). ``events`` memoises the provider's events by id
    and is filled here. F04's Today screen asks the same question with ``NO_RECORD``.
    """
    # Events are only looked up for bets every leg of which can be graded: those legs
    # were checked against the provider when they were saved.
    if bet.legs and all(leg_gradeable(leg) for leg in bet.legs):
        for leg in bet.legs:
            if leg.event_id and leg.event_id not in events:
                events[leg.event_id] = provider.get_event(leg.event_id)
    reason, request = _auto_grade(bet, events, three_way)
    if request is None:
        return reason or "not_gradeable", None
    try:
        return "ready_to_grade", work_out_settlement(bet, request, record=record)
    except (ApiError, QuantError):
        return "manual_result_required", None


def _pending_page(
    db: Session, user_id: str, after: tuple[datetime, str] | None, size: int
) -> list[Bet]:
    """The next ``size`` pending bets of the user, oldest first, after the ``after`` key."""
    query = select(Bet).where(Bet.user_id == user_id, Bet.status == "pending")
    if after is not None:
        placed_at, bet_id = after
        query = query.where(
            or_(Bet.placed_at > placed_at, and_(Bet.placed_at == placed_at, Bet.id > bet_id))
        )
    return list(db.scalars(query.order_by(Bet.placed_at, Bet.id).limit(size)))


def auto_settle(
    db: Session,
    user_id: str,
    provider: SportsDataProvider,
    max_settled: int | None = None,
    *,
    record: Recorder,
) -> tuple[int, list[Bet], list[tuple[str, str]], bool]:
    """Settle the user's pending bets whose legs can all be graded from final scores.

    Returns ``(checked, settled, skipped, has_more)``. Grading is :func:`quant.grade_leg`;
    the payout comes from :func:`settle`, the same path a manual settle takes. Nothing is
    committed here.

    Pending bets are read :data:`AUTO_SETTLE_BATCH` at a time, oldest first, and a bet
    that is skipped is dropped from the session, so one call never holds the whole
    account in memory. At most ``max_settled`` bets (:data:`AUTO_SETTLE_MAX_PER_CALL`
    unless given) are settled per call; ``has_more`` is true when the call stopped there
    with pending bets left unexamined.
    """
    if max_settled is None:
        max_settled = AUTO_SETTLE_MAX_PER_CALL
    three_way = {league.key: league.has_draw for league in provider.list_leagues()}
    events: dict[str, Event | None] = {}
    settled: list[Bet] = []
    skipped: list[tuple[str, str]] = []
    checked = 0
    after: tuple[datetime, str] | None = None
    while True:
        page = _pending_page(db, user_id, after, AUTO_SETTLE_BATCH)
        for bet in page:
            if len(settled) >= max_settled:
                return checked, settled, skipped, True
            checked += 1
            reason, worked = grade_pending(bet, provider, events, three_way, record=record)
            if worked is not None:
                write_settlement(bet, worked, "auto")
                settled.append(bet)
                continue
            skipped.append((bet.id, reason))
            db.expunge(bet)
        if len(page) < AUTO_SETTLE_BATCH:
            return checked, settled, skipped, False
        after = (page[-1].placed_at, page[-1].id)


# ------------------------------------------------------------- serialisation
_MONEY = Decimal("0.01")
_ODDS = Decimal("0.000001")
_PRICE_FIELDS = ("combined_price", "combined_decimal_odds", "potential_payout", "potential_profit")


def bet_input(bet: Bet) -> dict[str, object]:
    """The ``bet`` input of the tracker methods: the stored values as text. It never holds
    the stored payout or profit (they reach a method only through a verified record)."""
    return {
        "stake": codecs.number(bet.stake),
        "price": codecs.number(bet.odds_decimal),
        "price_source": bet.odds_source,
        "status": bet.status,
        "result": bet.result,
        "legs": [
            [
                leg.position,
                codecs.number(leg.odds_decimal),
                codecs.number(leg.closing_odds_decimal),
                codecs.number(leg.line),
                leg.result,
            ]
            for leg in bet.legs
        ],
    }


def _equal(text: object, column: Decimal | None, quantum: Decimal) -> bool:
    """A recorded value and a column value are the same number at the column's scale
    (SQLite reads ``Numeric`` through a float, so the last place can differ)."""
    if text is None or column is None:
        return text is None and column is None
    value = Decimal(str(text))
    return value.quantize(quantum, rounding=ROUND_HALF_UP) == Decimal(column).quantize(
        quantum, rounding=ROUND_HALF_UP
    )


def _reruns(record: dict[str, Any], input_name: str) -> bool:
    outputs = registry.run(record["method"], record["version"], **{input_name: record["inputs"]})
    return {k: str(v) for k, v in outputs.items()} == {
        k: str(v) for k, v in record["outputs"].items()
    }


def price_record_holds(bet: Bet, record: dict[str, Any] | None) -> bool:
    """Whether the price record describes the row: its output is the stored price, its
    inputs are the current leg prices, and rerunning it gives its outputs."""
    if record is None:
        return False
    try:
        legs = record["inputs"]["legs"]
        return (
            record["method"] == "tracker.parlay_price"
            and _equal(record["outputs"]["odds_decimal"], bet.odds_decimal, _ODDS)
            and len(legs) == len(bet.legs)
            and all(
                _equal(t, leg.odds_decimal, _ODDS) for t, leg in zip(legs, bet.legs, strict=True)
            )
            and _reruns(record, "pricing")
        )
    except (LookupError, TypeError, ValueError, ArithmeticError):
        return False


def settle_record_holds(bet: Bet, record: dict[str, Any] | None) -> bool:
    """Whether the settle record describes the row: its outputs are the stored result,
    payout and profit, its inputs that are columns hold their current values, and
    rerunning it gives its outputs."""
    if record is None:
        return False
    try:
        out, given, method = record["outputs"], record["inputs"], record["method"]
        if not (
            out["result"] == bet.result
            and _equal(out["payout"], bet.payout, _MONEY)
            and _equal(out["profit"], bet.profit, _MONEY)
            and _equal(given["stake"], bet.stake, _MONEY)
        ):
            return False
        if method == "tracker.settle_single":
            columns = _equal(given["price"], bet.odds_decimal, _ODDS)
        elif method == "tracker.settle_parlay":
            columns = len(given["legs"]) == len(bet.legs) and all(
                _equal(price, leg.odds_decimal, _ODDS) and result == leg_state(leg.result)
                for (price, result), leg in zip(given["legs"], bet.legs, strict=True)
            )
        elif method == "tracker.imported_settlement":
            columns = given["result"] == bet.result
        else:
            return False
        return columns and _reruns(record, "settlement")
    except (LookupError, TypeError, ValueError, ArithmeticError):
        return False


def _marker(record: object) -> Any:
    return "method_not_recorded" if record is None else "stored_value_differs"


def _price_numbers(
    c: Calc, bet: Bet, state: dict[str, object], prov: Provenance, dollars: DollarView
) -> tuple[Any, Any, Any]:
    """The shown price, the potential payout and profit, and (Dollar View, F06) the price
    restated per $100 or ``None``: the restatement takes the price exactly as the shown
    price does, in each branch."""
    bind_shown = {"combined_price": "price", "combined_decimal_odds": "decimal4"}
    bind_potential = {"potential_payout": "payout", "potential_profit": "profit"}
    bind_dollars = {"combined_price_dollars": "price"}
    if bet.odds_source == "legs" and prov.enabled:
        record = bet.price_record
        if price_record_holds(bet, record):
            assert record is not None
            stored = c.stored(record, "pricing")
            link = {"price": (stored, "odds_decimal")}
            return (
                c.calc("tracker.shown_price", links=link, bind=bind_shown),
                c.calc("tracker.potential", bet=state, links=link, bind=bind_potential),
                c.calc("dollars.bet_price", links=link, bind=bind_dollars) if dollars.on else None,
            )
        for path in _PRICE_FIELDS:
            c.mark(path, _marker(record))
        if dollars.on:
            c.mark("combined_price_dollars", _marker(record))
        return (
            registry.run("tracker.shown_price", price=state["price"]),
            registry.run("tracker.potential", bet=state, price=state["price"]),
            registry.run("dollars.bet_price", price=state["price"]) if dollars.on else None,
        )
    return (
        c.calc("tracker.shown_price", price=state["price"], bind=bind_shown),
        c.calc("tracker.potential", bet=state, price=state["price"], bind=bind_potential),
        c.calc("dollars.bet_price", price=state["price"], bind=bind_dollars)
        if dollars.on
        else None,
    )


def _money_numbers(c: Calc, bet: Bet, state: dict[str, object], prov: Provenance) -> Any:
    bind = {"payout": "payout", "profit": "profit"}
    if bet.payout is None:
        return c.calc("tracker.unsettled", bet=state, bind=bind)
    if prov.enabled:
        record = bet.settle_record
        if settle_record_holds(bet, record):
            assert record is not None
            stored = c.stored(record, "settlement")
            return c.calc(
                "tracker.shown_money",
                links={"payout": (stored, "payout"), "profit": (stored, "profit")},
                bind=bind,
            )
        c.mark("payout", _marker(record))
        c.mark("profit", _marker(record))
        return registry.run(
            "tracker.shown_money",
            payout=codecs.number(bet.payout),
            profit=codecs.number(bet.profit),
        )
    return c.calc(
        "tracker.shown_money", payout=codecs.number(bet.payout), profit=codecs.number(bet.profit)
    )


def bet_out(
    bet: Bet, prov: Provenance = NO_PROVENANCE, dollars: DollarView = DOLLARS_OFF
) -> BetOut:
    """The bet as a response.

    Never raises for a stored row. A row from before the storage checks can hold a price
    of 1.000000 or a stake of 0.00; its prices are read through
    :func:`storage.shown_odds`, a stake of 0 has a potential payout and profit of 0, and
    no CLV is computed from a price that is not above 1 or from leg prices whose product
    is beyond the price column.

    With provenance, a stored number is explained by its record only when the record still
    describes the row (``price_record_holds``, ``settle_record_holds``); otherwise every
    field that depends on it carries a marker and no method or time is claimed.

    With Dollar View on (F06) every price carries its restatement per $100, passed in the
    same constructor call as the price and computed from the same stored value.
    """
    c = prov.carrier()
    state = bet_input(bet)
    entered = c.calc(
        "tracker.entered",
        bet=state,
        bind={
            "stake": "stake",
            "legs[*].position": "leg_positions",
            "legs[*].line": "leg_lines",
            "legs[*].price": "leg_prices",
            "legs[*].closing_price": "leg_closing_prices",
        },
    )
    shown, possible, restated = _price_numbers(c, bet, state, prov, dollars)
    leg_dollars = (
        c.calc(
            "dollars.bet_legs",
            bet=state,
            bind={"legs[*].dollars": "legs", "legs[*].closing_price_dollars": "closing_legs"},
        )
        if dollars.on
        else None
    )
    amounts = _money_numbers(c, bet, state, prov)
    clv = c.calc("tracker.bet_clv", bet=state, bind={"clv": "clv"})
    leg_clvs = c.calc("tracker.leg_clv", bet=state, bind={"legs[*].clv": "clvs"})
    out = BetOut(
        id=bet.id,
        bet_type=bet.bet_type,  # type: ignore[arg-type]
        status=bet.status,  # type: ignore[arg-type]
        result=bet.result,  # type: ignore[arg-type]
        sport=bet.sport,
        sportsbook=bet.sportsbook,
        stake=entered["stake"],
        combined_price=PriceOut(**shown["price"]),
        combined_price_dollars=dollars_out(restated["price"]) if restated else None,
        combined_decimal_odds=shown["decimal4"],
        odds_source=bet.odds_source,  # type: ignore[arg-type]
        potential_payout=possible["payout"],
        potential_profit=possible["profit"],
        payout=amounts["payout"],
        profit=amounts["profit"],
        clv=clv["clv"],
        notes=bet.notes,
        placed_at=bet.placed_at,
        settled_at=bet.settled_at,
        settled_by=bet.settled_by,  # type: ignore[arg-type]
        source=bet.source,  # type: ignore[arg-type]
        sync_connection_id=bet.sync_connection_id,
        external_bet_id=bet.external_bet_id,
        legs=[
            BetLegOut(
                id=leg.id,
                position=entered["leg_positions"][i],
                selection=leg.selection,
                market=leg.market,
                league=leg.league,
                event_id=leg.event_id,
                event_label=leg.event_label,
                line=entered["leg_lines"][i],
                price=PriceOut(**entered["leg_prices"][i]),
                closing_price=(
                    PriceOut(**entered["leg_closing_prices"][i])
                    if entered["leg_closing_prices"][i] is not None
                    else None
                ),
                clv=leg_clvs["clvs"][i],
                result=leg.result,  # type: ignore[arg-type]
                outcome_key=leg.outcome_key,  # type: ignore[arg-type]
                gradeable=leg_gradeable(leg),
                dollars=dollars_out(leg_dollars["legs"][i]) if leg_dollars else None,
                closing_price_dollars=(
                    dollars_out(leg_dollars["closing_legs"][i]) if leg_dollars else None
                ),
            )
            for i, leg in enumerate(bet.legs)
        ],
        created_at=bet.created_at,
        updated_at=bet.updated_at,
    )
    return c.seal(out)


def bet_json(
    bet: Bet, prov: Provenance = NO_PROVENANCE, dollars: DollarView = DOLLARS_OFF
) -> bytes:
    """:func:`bet_out` as the JSON text the response model serialises to. With Dollar View
    on, the bet passes the boundary check first (``dollar_view.verify``)."""
    out = bet_out(bet, prov, dollars)
    if dollars.on:
        from ..dollar_view.verify import verify

        verify(out)
    return out.__pydantic_serializer__.to_json(out)


def bet_clv(bet: Bet) -> float | None:
    """Price-based CLV of the whole bet (``tracker.bet_clv``); needs a closing price on
    every leg."""
    return registry.run("tracker.bet_clv", bet=bet_input(bet))["clv"]  # type: ignore[no-any-return]


# ------------------------------------------------------- facts for the totals
@dataclass(frozen=True, slots=True)
class BetFacts:
    """What the summary and the analytics read of one bet, without its legs.

    Loading these instead of the mapped ``Bet`` rows keeps both routes small for an
    account at the bet cap: a bet with twenty legs and long notes is one short record
    here. ``odds_decimal`` is the price as :func:`storage.shown_odds` reads it.
    """

    id: str
    status: str
    result: str | None
    sport: str
    sportsbook: str
    bet_type: str
    stake: Decimal
    profit: Decimal | None
    odds_decimal: Decimal
    placed_at: datetime
    settled_at: datetime | None
    #: The market of a single-leg bet, "multiple" for several legs, "unknown" for none.
    market_key: str
    #: Price-based CLV as a fraction; ``None`` unless every leg has a closing price.
    clv: float | None


def _market_key(leg_count: int, first_market: str) -> str:
    if leg_count == 1:
        return first_market
    return "multiple" if leg_count else "unknown"


def facts_of(bet: Bet) -> BetFacts:
    """:class:`BetFacts` of a loaded bet (the same values :func:`load_bet_facts` reads)."""
    return BetFacts(
        id=bet.id,
        status=bet.status,
        result=bet.result,
        sport=bet.sport,
        sportsbook=bet.sportsbook,
        bet_type=bet.bet_type,
        stake=bet.stake,
        profit=bet.profit,
        odds_decimal=shown_odds(bet.odds_decimal),
        placed_at=bet.placed_at,
        settled_at=bet.settled_at,
        market_key=_market_key(len(bet.legs), bet.legs[0].market if bet.legs else ""),
        clv=bet_clv(bet),
    )


def load_bet_facts(db: Session, user_id: str, settled_only: bool = False) -> list[BetFacts]:
    """:class:`BetFacts` for every bet of the user, read as plain columns.

    Two queries. The legs are streamed in bet and position order and folded into three
    values per bet: how many, the first leg's market, and the bet's CLV, computed by
    ``tracker.bet_clv`` from that bet's legs when the stream moves to the next bet. Memory
    grows with the number of bets, not with the number of legs or the size of the notes.
    """
    owned = [Bet.user_id == user_id]
    if settled_only:
        owned.append(Bet.status == "settled")
    # bet id -> (leg count, first market, CLV)
    legs: dict[str, tuple[int, str, float | None]] = {}
    current: str | None = None
    first_market = ""
    priced: list[list[object]] = []

    def finish() -> None:
        if current is not None:
            clv = registry.run("tracker.bet_clv", bet={"legs": priced})["clv"]
            legs[current] = (len(priced), first_market, clv)

    leg_rows = db.execute(
        select(BetLeg.bet_id, BetLeg.market, BetLeg.odds_decimal, BetLeg.closing_odds_decimal)
        .join(Bet, BetLeg.bet_id == Bet.id)
        .where(*owned)
        .order_by(BetLeg.bet_id, BetLeg.position)
        .execution_options(yield_per=2000)
    )
    for bet_id, market, odds, closing in leg_rows:
        if bet_id != current:
            finish()
            current, first_market, priced = bet_id, market, []
        priced.append([None, codecs.number(odds), codecs.number(closing), None, None])
    finish()

    facts: list[BetFacts] = []
    bet_rows = db.execute(
        select(
            Bet.id,
            Bet.status,
            Bet.result,
            Bet.sport,
            Bet.sportsbook,
            Bet.bet_type,
            Bet.stake,
            Bet.profit,
            Bet.odds_decimal,
            Bet.placed_at,
            Bet.settled_at,
        )
        .where(*owned)
        .execution_options(yield_per=2000)
    )
    for row in bet_rows:
        count, market, clv = legs.get(row.id, (0, "", None))
        facts.append(
            BetFacts(
                id=row.id,
                status=row.status,
                result=row.result,
                sport=row.sport,
                sportsbook=row.sportsbook,
                bet_type=row.bet_type,
                stake=row.stake,
                profit=row.profit,
                odds_decimal=shown_odds(row.odds_decimal),
                placed_at=row.placed_at,
                settled_at=row.settled_at,
                market_key=_market_key(count, market),
                clv=clv,
            )
        )
    return facts


def as_facts(bets: Sequence[Bet | BetFacts]) -> list[BetFacts]:
    return [bet if isinstance(bet, BetFacts) else facts_of(bet) for bet in bets]


def fact_lines(bets: Sequence[Bet | BetFacts]) -> list[list[object]]:
    """The ``facts`` input of ``tracker.summary`` and ``tracker.analytics``, in the order
    given (``load_bet_facts`` order: no ``ORDER BY``)."""
    return [
        [
            f.id,
            f.status,
            f.result,
            f.sport,
            f.sportsbook,
            f.bet_type,
            codecs.number(f.stake),
            codecs.number(f.profit),
            codecs.number(f.odds_decimal),
            codecs.iso(f.placed_at),
            codecs.iso(f.settled_at),
            f.market_key,
            f.clv,
        ]
        for f in as_facts(bets)
    ]


# -------------------------------------------------------------------- summary
def summarize(rows: Sequence[Bet | BetFacts], prov: Provenance = NO_PROVENANCE) -> BetSummaryOut:
    """Totals and breakdowns (``tracker.summary``). Takes loaded bets or
    :class:`BetFacts`; the route passes :func:`load_bet_facts`."""
    c = prov.carrier()
    out = c.calc(
        "tracker.summary",
        facts=fact_lines(rows),
        clv_method=registry.get("tracker.bet_clv").ref,
        bind={path: path for path in SUMMARY_OUTPUTS},
    )

    def rows_of(prefix: str) -> list[BreakdownRowOut]:
        columns = [
            out[f"{prefix}[*].{name}"] for name in ("key", "bets", "staked", "profit", "roi")
        ]
        return [
            BreakdownRowOut(key=key, bets=bets, staked=staked, profit=profit, roi=roi)
            for key, bets, staked, profit, roi in zip(*columns, strict=True)
        ]

    groups = {prefix: rows_of(prefix) for prefix in SUMMARY_GROUPS}
    return c.seal(
        BetSummaryOut(
            totals=BetTotalsOut(
                **{
                    path.removeprefix("totals."): out[path]
                    for path in SUMMARY_OUTPUTS
                    if path.startswith("totals.")
                }
            ),
            by_sport=groups["by_sport"],
            by_market=groups["by_market"],
            by_sportsbook=groups["by_sportsbook"],
            by_bet_type=groups["by_bet_type"],
            timeline=[
                TimelinePointOut(date=date.fromisoformat(day), cumulative_profit=amount)
                for day, amount in zip(
                    out["timeline[*].date"], out["timeline[*].cumulative_profit"], strict=True
                )
            ],
            note=SUMMARY_NOTE,
        )
    )
