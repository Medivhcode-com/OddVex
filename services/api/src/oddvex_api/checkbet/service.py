"""Check My Bet (F01): the pipeline, from slip text to a priced answer.

``check_slip`` is the single entry point: read the text (or the image through the
``slip_reader`` feed), parse it, resolve the user's books, match every leg
conservatively, apply the same-game gate, read quotes only for matched legs, and build
every number through the registered methods. Without ``placed_at`` the prices are the
current board's; with it they come only from P0.1's snapshot archive as of that time.

Nothing here stores or logs slip text: the log line holds counts only.
"""

from __future__ import annotations

import base64
import binascii
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache

from sqlalchemy.orm import Session

from ..archive.capture import FLAG as ARCHIVE_FLAG
from ..archive.placement import resolve_books
from ..archive.view import READ_ATTEMPTS, ArchiveBusy, ArchiveView, board_at
from ..bets.schemas import MAX_STAKE
from ..board import Board
from ..config import Settings
from ..errors import ApiError
from ..flags.service import is_enabled
from ..providers import Event, SportsDataProvider
from ..providers.base import MAX_CLOCK_SKEW_SECONDS
from ..providers.feeds import FeedContractError
from ..providers.feeds.access import feeds_for
from . import pricing
from .matcher import (
    UNREADABLE,
    Candidates,
    Resolved,
    game_known,
    match_leg,
    possible_games,
    same_game,
    text_reason,
)
from .parser import (
    MAX_TEXT_CHARS,
    Lexicon,
    ParsedSlip,
    PlayerName,
    SlipRefused,
    TeamName,
    parse,
)
from .reasons import CAVEAT, METHOD
from .schemas import (
    MAX_IMAGE_BYTES,
    BetDraftLegOut,
    BetDraftOut,
    CheckedLegOut,
    CombinedOut,
    SlipCheckIn,
    SlipCheckOut,
    SlipSportsbookOut,
    control_characters,
)

logger = logging.getLogger("oddvex.checkbet")

FEATURE = "check_my_bet.checks_per_day"

_MAGIC = {
    "image/png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/webp": lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP",
}


def _refused(error: SlipRefused) -> ApiError:
    return ApiError(422, error.code, error.message, details=error.details or None)


def _image_text(
    db: Session, settings: Settings, provider: SportsDataProvider, body: SlipCheckIn
) -> str:
    image = body.image
    assert image is not None
    not_accepted = ApiError(
        422,
        "image_not_accepted",
        f"Send a PNG, JPEG or WebP image of at most {MAX_IMAGE_BYTES:,} bytes, base64.",
    )
    try:
        data = base64.b64decode(image.data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise not_accepted from None
    if not 1 <= len(data) <= MAX_IMAGE_BYTES or not _MAGIC[image.media_type](data):
        raise not_accepted
    try:
        reading = feeds_for(db, settings, provider).slip_reader.read_slip(data, image.media_type)
    except FeedContractError:
        logger.warning("slip_reader_contract_error")
        reading = None
    if reading is None:
        raise ApiError(
            422,
            "slip_not_read",
            "OddVex could not read a bet slip in this image. Paste or type the slip instead.",
        )
    text = "\n".join(reading.lines)
    if not text.strip():
        raise _refused(SlipRefused("no_legs_found", "No bet was found in this slip."))
    if len(text) > MAX_TEXT_CHARS or control_characters(text):
        raise _refused(
            SlipRefused(
                "slip_too_long",
                f"A slip may have at most {MAX_TEXT_CHARS:,} characters.",
                {"max_chars": MAX_TEXT_CHARS},
            )
        )
    return text


#: How many lexicons are kept between requests (one per distinct set of names the provider
#: listed). Building one compiles a regular expression of every team and player name, which
#: costs tens of milliseconds for a few thousand players; the names change rarely.
LEXICON_CACHE_SIZE = 2


@lru_cache(maxsize=LEXICON_CACHE_SIZE)
def _lexicon(
    teams: tuple[TeamName, ...],
    players: tuple[PlayerName, ...],
    sportsbooks: tuple[tuple[str, str], ...],
    leagues: tuple[str, ...],
) -> Lexicon:
    return Lexicon(teams, players, sportsbooks, leagues)


def lexicon_of(provider: SportsDataProvider) -> Lexicon:
    """The lexicon of the provider's current names. It is kept, keyed by the names
    themselves, so a request reuses it while the names are unchanged and a change of any
    name builds a new one; a :class:`Lexicon` is never changed after it is built."""
    return _lexicon(
        tuple(
            TeamName(t.id, t.league, t.name, t.city, t.nickname, t.abbreviation)
            for t in provider.list_teams()
        ),
        tuple(PlayerName(p.id, p.name, p.team_id) for p in provider.list_players()),
        tuple((b.key, b.name) for b in provider.list_sportsbooks()),
        tuple(league.key for league in provider.list_leagues()),
    )


@dataclass
class _Priced:
    """The resolved legs and what was read for them, before any carrier is built."""

    resolved: list[Resolved]
    quoted: dict[int, pricing.Quoted]


def _current(board: Board, slip: ParsedSlip, lexicon: Lexicon) -> _Priced:
    provider = board.provider
    leagues = {league.key: league for league in provider.list_leagues()}
    listing = provider.list_events()
    events = {e.id: e for e in listing}
    candidates = Candidates.current(listing)
    resolved = same_game([match_leg(leg, lexicon, candidates, leagues) for leg in slip.legs])
    quoted: dict[int, pricing.Quoted] = {}
    for index, item in enumerate(resolved):
        if item.match is not None and item.reason is None:
            quoted[index] = pricing.read_quotes(item.match, events[item.match.event_id], board)
    return _Priced(resolved, quoted)


def _unavailable(slip: ParsedSlip, lexicon: Lexicon, reason: str, events: list[Event]) -> _Priced:
    """Every leg the text alone does not refuse gets ``reason``; nothing is matched."""
    resolved = [
        Resolved(
            leg,
            None,
            text_reason(leg) or reason,
            possible_games(leg, lexicon, events),
            game_known(leg, lexicon),
        )
        for leg in slip.legs
    ]
    return _Priced(resolved, {})


def _archive_attempt(
    db: Session,
    provider: SportsDataProvider,
    settings: Settings,
    placed_at: datetime,
    slip: ParsedSlip,
    lexicon: Lexicon,
) -> tuple[_Priced, ArchiveView]:
    view = ArchiveView(db, provider, placed_at, settings)
    listing = provider.list_events()
    status = view.listing_status()
    if status != "captured":
        return _unavailable(slip, lexicon, status, listing), view
    leagues = {league.key: league for league in provider.list_leagues()}
    candidates = Candidates.archive(view.list_events(), listing)
    resolved = same_game([match_leg(leg, lexicon, candidates, leagues) for leg in slip.legs])
    quoted: dict[int, pricing.Quoted] = {}
    for index, item in enumerate(resolved):
        match = item.match
        if match is None or item.reason is not None:
            continue
        coverage = view.coverage(match.event_id)
        event = view.get_event(match.event_id)
        if coverage.status != "captured" or event is None:
            resolved[index] = Resolved(
                item.leg, match, coverage.status, item.games, item.game_known
            )
            continue
        read = pricing.read_quotes(match, event, board_at(view, coverage))
        quoted[index] = pricing.Quoted(read.quotes, read.clock, coverage.captured_at)
    return _Priced(resolved, quoted), view


def _archive(
    db: Session,
    provider: SportsDataProvider,
    settings: Settings,
    placed_at: datetime,
    slip: ParsedSlip,
    lexicon: Lexicon,
) -> _Priced:
    """P0.1's retry loop: an attempt counts only when the view says every row it read was
    there together; the carriers are built afterwards, from the attempt that settled."""
    for _ in range(READ_ATTEMPTS):
        priced, view = _archive_attempt(db, provider, settings, placed_at, slip, lexicon)
        if view.settled():
            return priced
    raise ArchiveBusy("the prune kept changing the rows this check needs")


def _stake(value: Decimal | None) -> float | None:
    if value is None or not Decimal(0) < value <= Decimal(MAX_STAKE):
        return None
    return float(value)


def _american(value: int) -> str:
    return f"{value:+d}"


def _draft(
    legs: list[CheckedLegOut],
    resolved: list[Resolved],
    slip: ParsedSlip,
    combined: CombinedOut | None,
    stake: float | None,
    sportsbook: str | None,
    placed_at: datetime | None,
) -> tuple[BetDraftOut | None, list[str]]:
    missing: list[str] = []
    readable = all(item.reason not in UNREADABLE for item in resolved)
    priced = all(item.leg.offered is not None for item in resolved)
    # ``check.slip`` decides whether the legs read are the slip it says it is; the draft
    # follows its answer and never records a different bet.
    whole = combined is None or combined.reason != "legs_differ"
    if not readable:
        missing.append("readable_legs")
    if not priced:
        missing.append("leg_prices")
    if not whole:
        missing.append("all_legs")
    if stake is None:
        missing.append("stake")
    if sportsbook is None:
        missing.append("sportsbook")
    if not readable or not priced or not whole:
        return None, missing
    if len(legs) == 1:
        bet_type = "straight"
    elif any(item.reason == "same_game" for item in resolved):
        bet_type = "sgp"
    else:
        bet_type = "parlay"
    draft_legs: list[BetDraftLegOut] = []
    for item in resolved:
        offered = item.leg.offered
        assert offered is not None
        match = item.match
        if match is not None:
            draft_legs.append(
                BetDraftLegOut(
                    selection=match.selection,
                    market=match.market,
                    league=match.league,
                    event_id=match.event_id,
                    event_label=match.event_label,
                    line=match.line,
                    outcome_key=match.outcome_key,  # type: ignore[arg-type]
                    odds=_american(offered),
                )
            )
        else:
            draft_legs.append(
                BetDraftLegOut(selection=item.leg.text, market="other", odds=_american(offered))
            )
    total = slip.offered_total
    return (
        BetDraftOut(
            bet_type=bet_type,  # type: ignore[arg-type]
            stake=stake,
            sportsbook=sportsbook,
            placed_at=placed_at,
            odds=_american(total) if total is not None and len(legs) > 1 else None,
            legs=draft_legs,
        ),
        missing,
    )


def check_slip(
    db: Session,
    settings: Settings,
    board: Board,
    user_id: str,
    body: SlipCheckIn,
    books_param: str | None,
) -> SlipCheckOut:
    provider = board.provider
    now = board.now
    source = "image" if body.image is not None else "text"
    recognized = _image_text(db, settings, provider, body) if body.image is not None else None
    text = recognized if recognized is not None else body.text
    assert text is not None
    lexicon = lexicon_of(provider)
    try:
        slip = parse(text, lexicon)
    except SlipRefused as error:
        raise _refused(error) from None
    books, books_source = resolve_books(db, provider, user_id, books_param)
    book_ids = {b.key: b.id for b in provider.list_sportsbooks()}
    books_used = [book_ids[k] for k in books if k in book_ids]
    placed_at = body.placed_at.astimezone(UTC) if body.placed_at is not None else None
    if placed_at is not None and placed_at > now + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
        raise ApiError(
            422,
            "placed_at_in_future",
            "The time the bet was placed is in the future.",
            details={"now": now.isoformat()},
        )
    if placed_at is None:
        instant, pricing_mode = now, "current"
        priced = _current(board, slip, lexicon)
    else:
        instant, pricing_mode = placed_at, "archive"
        if not is_enabled(db, ARCHIVE_FLAG, settings):
            priced = _unavailable(slip, lexicon, "archive_unavailable", provider.list_events())
        else:
            priced = _archive(db, provider, settings, placed_at, slip, lexicon)
    prov = board.prov
    legs = [
        pricing.build_leg(prov, board, instant, item, priced.quoted.get(index), books_used)
        for index, item in enumerate(priced.resolved)
    ]
    entries = [
        pricing.slip_entry(item, priced.quoted.get(index), books_used)
        for index, item in enumerate(priced.resolved)
    ]
    combined = pricing.build_combined(
        prov,
        instant,
        entries,
        slip.offered_total,
        slip.offered_rule,
        slip.stated_legs,
        slip.parlay_stated,
    )
    stake = _stake(slip.stake)
    sportsbook = (
        SlipSportsbookOut(
            text=slip.sportsbook_text,
            ref=board.book_ref(book_ids[slip.sportsbook_key])
            if slip.sportsbook_key in book_ids
            else None,
        )
        if slip.sportsbook_text is not None
        else None
    )
    log_draft, missing = _draft(
        legs,
        priced.resolved,
        slip,
        combined,
        stake,
        sportsbook.text if sportsbook is not None else None,
        placed_at,
    )
    priced_count = sum(1 for leg in legs if leg.status == "priced")
    logger.info(
        "check_my_bet",
        extra={
            "legs": len(legs),
            "priced": priced_count,
            "cannot_price": len(legs) - priced_count,
            "pricing": pricing_mode,
            "source": source,
        },
    )
    return SlipCheckOut(
        data_mode=provider.data_mode,  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        recognized_text=recognized,
        pricing=pricing_mode,  # type: ignore[arg-type]
        priced_as_of=instant,
        books=books,
        books_source=books_source,  # type: ignore[arg-type]
        legs=legs,
        combined=combined,
        stake=stake,
        sportsbook=sportsbook,
        ignored_lines=slip.ignored_lines,
        log_draft=log_draft,
        log_draft_missing=missing,  # type: ignore[arg-type]
        method=METHOD,
        caveat=CAVEAT,
    )
