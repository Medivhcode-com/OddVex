"""Bet tracker routes. Every query is scoped to the authenticated user.

Every route that writes builds its answer before it commits, so a request that ends in an
error has stored nothing. The write routes share the per-user write limit
(``ratelimit.user_rate_limit("writes")``).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker, undefer

from ..bettags import copy as tag_copy
from ..bettags import csvio
from ..bettags import service as tag_service
from ..bettags.schemas import BetCsvImportIn, BetCsvImportOut, BetCsvPageOut
from ..db import Bet, BetLeg, BetTagLink, User
from ..deps import CurrentUserDep, DbDep, NowDep, ProviderDep, SettingsDep, write_audit
from ..dollar_view.deps import DollarViewDep
from ..dollar_view.verify import DollarViewIncomplete, verified
from ..dollar_view.view import DOLLARS_OFF, DollarView
from ..entitlements.service import Access, entitlements_of, require_entitlement
from ..errors import (
    AUTH_ERROR_RESPONSES,
    NOT_FOUND_RESPONSE,
    RATE_LIMIT_RESPONSE,
    ErrorResponse,
    not_found,
)
from ..flags.service import is_enabled, require_flag
from ..notifications import service as notifications
from ..notifications import templates
from ..provenance.collector import NO_PROVENANCE, Provenance
from ..provenance.deps import ProvBuildDep, ProvDep, checked
from ..provenance.records import Recorder, record_for
from ..providers import SportsDataProvider
from ..ratelimit import UserStreamResponse, take_user_stream_slot, user_exclusive, user_rate_limit
from ..textnorm import fold
from . import analytics, service
from .schemas import (
    AutoSettleOut,
    AutoSettleSkipOut,
    BetAnalyticsOut,
    BetCreate,
    BetOut,
    BetSettleRequest,
    BetSort,
    BetStatusFilter,
    BetSummaryOut,
    BetType,
    BetUpdate,
)

router = APIRouter(prefix="/bets", tags=["bets"], responses=AUTH_ERROR_RESPONSES)

_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorResponse, "description": "The bet is already settled"}
}
#: Bets ``GET /v1/bets`` reads from the database, and sends, at a time. A bet can carry 20
#: legs and 2,000 characters of notes, about 20 KB of JSON, so a batch is about a megabyte.
LIST_BATCH = 50
#: Per-user ceilings on bet writes (per minute and per day), whatever the address.
_WRITE_LIMIT = Depends(user_rate_limit("writes"))


def _with_records(query: Any, prov: Provenance) -> Any:
    """``query`` loading the record columns too, only when provenance is built."""
    if prov.enabled:
        return query.options(undefer(Bet.price_record), undefer(Bet.settle_record))
    return query


def _owned_bet(db: Session, user_id: str, bet_id: str, prov: Provenance = NO_PROVENANCE) -> Bet:
    """Fetch a bet by id *and* owner. Another user's bet is indistinguishable from a missing one."""
    bet = db.scalar(
        _with_records(select(Bet).where(Bet.id == bet_id, Bet.user_id == user_id), prov)
    )
    if bet is None:
        raise not_found("Bet", bet_id)
    return bet


def _batch_json(
    session_factory: sessionmaker[Session],
    user_id: str,
    ids: Sequence[str],
    prov: Provenance = NO_PROVENANCE,
    dollars: DollarView = DOLLARS_OFF,
    with_tags: bool = False,
) -> bytes:
    """The user's bets with these ids as JSON texts joined by commas, in the order given.

    Read in a session of its own that is closed before this returns, and nothing but the
    text is kept. An id that is not a bet of the user (deleted since) is left out. With
    ``with_tags`` (F15) each bet carries ``tag_ids``, read with one query for the batch.
    """
    with session_factory() as session:
        rows = {
            bet.id: bet
            for bet in session.scalars(
                _with_records(select(Bet).where(Bet.user_id == user_id, Bet.id.in_(ids)), prov)
            )
        }
        if with_tags:
            present = [bet_id for bet_id in ids if bet_id in rows]
            tagged = tag_service.tag_ids_of_bets(session, user_id, present)
            parts = []
            for bet_id in present:
                # Dollar View (F06): the same boundary check ``service.bet_json`` runs.
                out = verified(dollars, service.bet_out(rows[bet_id], prov, dollars))
                out.tag_ids = tagged[bet_id]
                parts.append(out.__pydantic_serializer__.to_json(out))
            return b",".join(parts)
        if not prov.enabled and not dollars.on:
            return b",".join(service.bet_json(rows[bet_id]) for bet_id in ids if bet_id in rows)
        return b",".join(
            service.bet_json(rows[bet_id], prov, dollars) for bet_id in ids if bet_id in rows
        )


def page_chunks(
    session_factory: sessionmaker[Session],
    user_id: str,
    ids: Sequence[str],
    prov: Provenance = NO_PROVENANCE,
    dollars: DollarView = DOLLARS_OFF,
    with_tags: bool = False,
) -> Iterator[bytes]:
    """A JSON array of the user's bets with these ids, :data:`LIST_BATCH` bets per chunk.

    While a chunk is on its way to the client this holds that chunk and no database
    connection, so a page of 1,000 large bets costs one batch of memory, not the page.

    With Dollar View on (F06) each batch passes the boundary check before it is sent. The
    answer has started by then and cannot become a 500, so a batch that fails it ends the
    stream there, without the closing bracket (logged by the check): the client gets a
    body it cannot parse, never one with some prices restated and others not.
    """
    opened = False
    for start in range(0, len(ids), LIST_BATCH):
        try:
            chunk = _batch_json(
                session_factory,
                user_id,
                ids[start : start + LIST_BATCH],
                prov,
                dollars,
                with_tags,
            )
        except DollarViewIncomplete:
            return
        if chunk:
            yield (b"," if opened else b"[") + chunk
            opened = True
    yield b"]" if opened else b"[]"


# ------------------------------------------- list_bets parameters of bet tags (F15)
#: ``tag`` and ``include_tags`` are read as raw text, never checked by FastAPI, because
#: they exist only while ``bet_tags`` is on: off, they must be ignored whatever they hold,
#: as any unknown query value was before F15. They are checked here once the flag is on,
#: with the same rules and the same 422 a declared parameter gets. The OpenAPI document
#: describes them from :data:`_TAG_QUERY_DOCS` (FastAPI appends it to the operation).
_TAG_ID_RULE: TypeAdapter[str] = TypeAdapter(
    Annotated[str, StringConstraints(min_length=1, max_length=32)]
)
_INCLUDE_TAGS_RULE: TypeAdapter[bool] = TypeAdapter(bool)
_TAG_QUERY_DOCS: dict[str, Any] = {
    "parameters": [
        {
            "name": "tag",
            "in": "query",
            "required": False,
            "description": "A tag id (bet tags on only).",
            "schema": {
                "anyOf": [{"type": "string", "minLength": 1, "maxLength": 32}, {"type": "null"}],
                "description": "A tag id (bet tags on only).",
                "title": "Tag",
            },
        },
        {
            "name": "include_tags",
            "in": "query",
            "required": False,
            "description": "Add `tag_ids` to each bet (bet tags on only).",
            "schema": {
                "type": "boolean",
                "default": False,
                "description": "Add `tag_ids` to each bet (bet tags on only).",
                "title": "Include Tags",
            },
        },
    ]
}


def _checked_query[T](rule: TypeAdapter[T], name: str, value: str) -> T:
    """``value`` of the query parameter ``name`` checked by ``rule``; a value it refuses
    raises the 422 FastAPI raises for a declared parameter (location ``query``, ``name``)."""
    try:
        return rule.validate_python(value)
    except ValidationError as exc:
        raise RequestValidationError(
            [{**error, "loc": ("query", name, *error["loc"])} for error in exc.errors()]
        ) from None


@router.get(
    "",
    response_model=list[BetOut],
    operation_id="list_bets",
    summary="Your bets, newest first",
    description=(
        "Filters combine with AND. `market` matches bets with at least one leg in that "
        "market. `sort` takes a field name, prefixed with `-` for descending; bets without "
        "a profit (pending) sort last either way.\n\n"
        "The page is one JSON array, as documented, but it is streamed: the bets are read "
        "and sent a batch at a time, so the response has no `Content-Length`. Read it to "
        "the end and parse it once. Which bets are on the page, and their order, is "
        "decided when the request starts. One account can have "
        "`ODDVEX_RATE_LIMIT_USER_STREAMS_AT_ONCE` (default 8) streamed responses in "
        "progress at the same moment, this list and the data export together: one more "
        "answers 429 `rate_limited` with `Retry-After`.\n\n"
        "While bet tags are on (`bet_tags` flag), `tag` keeps the bets carrying that tag "
        "(another account's or a missing tag is 404) and `include_tags=true` adds "
        "`tag_ids` to each bet. While the flag is off both are ignored, whatever they "
        "hold, as any unknown query value is."
    ),
    responses=RATE_LIMIT_RESPONSE,
    openapi_extra=_TAG_QUERY_DOCS,
)
def list_bets(
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    prov: ProvDep,
    dollars: DollarViewDep,
    settings: SettingsDep,
    now: NowDep,
    status: Annotated[
        BetStatusFilter | None,
        Query(description="pending, settled, or a specific result such as won"),
    ] = None,
    sport: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort: Annotated[BetSort, Query(description="Default: -placed_at (newest first)")] = (
        "-placed_at"
    ),
    market: Annotated[str | None, Query(max_length=40)] = None,
    sportsbook: Annotated[
        str | None, Query(max_length=80, description="Exact name, case-insensitive")
    ] = None,
    bet_type: Annotated[BetType | None, Query()] = None,
    # Raw text, unchecked here: see ``_checked_query`` (documented by ``_TAG_QUERY_DOCS``).
    tag: Annotated[str | None, Query(include_in_schema=False)] = None,
    include_tags: Annotated[str | None, Query(include_in_schema=False)] = None,
) -> Response:
    user_id = user.id
    query = select(Bet.id).where(Bet.user_id == user_id)
    with_tags = False
    # F15: when either parameter is in the query, one flag read decides whether they are
    # used. Off, they are ignored like any unknown query value; on, they are checked.
    if (tag is not None or include_tags is not None) and is_enabled(db, "bet_tags", settings):
        tag_id = None if tag is None else _checked_query(_TAG_ID_RULE, "tag", tag)
        if include_tags is not None:
            with_tags = _checked_query(_INCLUDE_TAGS_RULE, "include_tags", include_tags)
        entitlements_of(db, user, now, settings).require("bet_tags")
        if tag_id is not None:
            tag_service.owned_tag(db, user_id, tag_id)
            query = query.where(
                Bet.id.in_(select(BetTagLink.bet_id).where(BetTagLink.tag_id == tag_id))
            )
    if status in ("pending", "settled"):
        query = query.where(Bet.status == status)
    elif status is not None:
        query = query.where(Bet.result == status)
    if sport:
        query = query.where(Bet.sport == sport.strip().lower())
    if market and market.strip():
        query = query.where(Bet.legs.any(BetLeg.market == market.strip().lower()))
    if sportsbook and sportsbook.strip():
        # Compared against a key folded in Python (``textnorm.fold``), not SQL ``lower()``,
        # which only folds ASCII on SQLite and on PostgreSQL with the C locale.
        query = query.where(Bet.sportsbook_key == fold(sportsbook))
    if bet_type is not None:
        query = query.where(Bet.bet_type == bet_type)
    column = {"placed_at": Bet.placed_at, "stake": Bet.stake, "profit": Bet.profit}[
        sort.lstrip("-")
    ]
    direction = column.desc() if sort.startswith("-") else column.asc()
    # ``IS NULL`` first keeps the ordering of nulls identical on SQLite and PostgreSQL.
    query = query.order_by(column.is_(None), direction, Bet.placed_at.desc(), Bet.id)
    # One statement decides which bets are on the page and in what order: only their ids
    # are read here. The bets themselves are read and sent a batch at a time by
    # ``page_chunks``, each batch in a session of its own, so this request's connection
    # goes back to the pool now and is not held while the client reads.
    ids = list(db.scalars(query.limit(limit).offset(offset)))
    db.close()
    release = take_user_stream_slot(request, user_id)
    return UserStreamResponse(
        page_chunks(request.app.state.session_factory, user_id, ids, prov, dollars, with_tags),
        release,
        media_type="application/json",
    )


@router.post(
    "",
    response_model=BetOut,
    status_code=201,
    operation_id="create_bet",
    summary="Record a bet you placed elsewhere",
    description=(
        "OddVex never places wagers. This only records a bet for tracking. If you set a "
        "weekly staking reminder and this bet takes the week's total to or past it, a "
        "`stake_reminder` notification is created; the bet is saved either way.\n\n"
        "The bet is checked completely before anything is saved. Prices are stored as "
        "decimal odds with six decimal places and stakes in cents: a price that would be "
        "stored as 1.000000 or less (`invalid_decimal_odds`), a price or combined parlay "
        "price above 9999999999.999999 (`odds_out_of_range`), a stake that would be "
        "stored as 0.00 (`invalid_stake`) and a stake and price whose payout is above "
        "999999999999.99 (`payout_out_of_range`) are each a 422, and a 422 never saves "
        "anything.\n\n"
        "**Retrying safely.** Send `client_request_id` (8 to 64 characters from "
        "`A-Z a-z 0-9 _ -`, for example a UUID made once per filled-in form) and send the "
        "same value again when you retry a create whose answer you did not receive. The "
        "first request stores the bet and answers 201. Every later request from the same "
        "account with the same id answers **200** with the bet that was stored the first "
        "time: no second bet, no second audit entry and no second staking reminder. The "
        "stored bet is returned even if the repeated body differs, so use a new id for a "
        "new or edited bet. This also holds when the retry arrives while the first "
        "request is still running. A repeat is still a request: a body that does not "
        "pass this schema is a 422 and a request over the write limit is a 429, with or "
        "without a known id. An id is only compared within one account, and is "
        "free again once that bet is deleted.\n\n"
        "An account holds at most `ODDVEX_MAX_BETS_PER_USER` bets (default 5,000), "
        "imported bets included: at the cap this answers 409 `bet_limit_reached` with "
        "`details.max_bets`. Bet writes are limited per user (120 a minute and 2,000 a "
        "day by default): over the limit this answers 429 `rate_limited` with "
        "`Retry-After`."
    ),
    responses={
        200: {
            "model": BetOut,
            "description": (
                "A repeat of an earlier create with the same `client_request_id`: the "
                "bet stored the first time. Nothing new was saved"
            ),
        },
        409: {"model": ErrorResponse, "description": "The account holds the most bets it can"},
        **RATE_LIMIT_RESPONSE,
    },
    dependencies=[_WRITE_LIMIT],
)
def create_bet(
    body: BetCreate,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    response: Response,
    provider: ProviderDep,
    now: NowDep,
    settings: SettingsDep,
    prov: ProvBuildDep,
    dollars: DollarViewDep,
) -> BetOut:
    user_id = user.id
    request_id = body.client_request_id
    record = record_for(db, now, settings)

    def stored_earlier() -> BetOut | None:
        """The answer to a repeat: the bet this user already stored under the id."""
        if request_id is None:
            return None
        existing = service.find_by_client_request_id(db, user_id, request_id)
        if existing is None:
            return None
        response.status_code = 200
        return verified(dollars, checked(prov, service.bet_out(existing, prov, dollars)))

    # Looked up before anything else, so a repeat is answered whatever its body says
    # and however full the account is.
    if (repeat := stored_earlier()) is not None:
        return repeat
    body.legs = service.resolve_structured_legs(body.legs, provider)
    bet = service.create_bet(user_id, body, record=record)
    # Creates of one user wait here for each other (a row lock on PostgreSQL), so the
    # count below cannot be passed by requests that arrive together.
    db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    if service.count_bets(db, user_id) >= settings.max_bets_per_user:
        # The account is full. It may be full because of the first request with this
        # id, which was still running at the look-up above and has committed since
        # (this request waited for it at the lock): then this is a repeat, not a new bet.
        if (repeat := stored_earlier()) is not None:
            db.rollback()  # ends the transaction that holds the lock; nothing was written
            return repeat
        raise service.bet_limit_reached(settings.max_bets_per_user)
    staked_before = notifications.staked_this_week(db, user_id, now)
    db.add(bet)
    try:
        db.flush()
    except IntegrityError:
        # The same client_request_id was stored by a request that ran at the same time:
        # the unique index refused this one. Answer with the bet that won.
        db.rollback()
        if (repeat := stored_earlier()) is None:
            raise
        return repeat
    out = verified(dollars, checked(prov, service.bet_out(bet, prov, dollars)))
    write_audit(db, request, "bet.create", user_id=user_id, entity_type="bet", entity_id=bet.id)
    notifications.check_stake_reminder(db, user_id, staked_before, now, request)
    db.commit()
    return out


@router.get(
    "/summary",
    response_model=BetSummaryOut,
    operation_id="get_bet_summary",
    summary="Totals, breakdowns and cumulative profit for your bets",
)
def get_bet_summary(user: CurrentUserDep, db: DbDep, prov: ProvBuildDep) -> BetSummaryOut:
    # Plain columns, not mapped bets with their legs and notes: see BetFacts.
    return checked(prov, service.summarize(service.load_bet_facts(db, user.id), prov))


@router.get(
    "/analytics",
    response_model=BetAnalyticsOut,
    operation_id="get_bet_analytics",
    summary="Odds bands, weekdays, months, streaks, CLV and stake sizes for your settled bets",
    description=(
        "Computed only from your settled bets. Ratios are fractions. With fewer than 30 "
        "settled bets `sample_note` says the results are mostly noise. Behind the "
        "`tracker_analytics` flag."
    ),
    dependencies=[Depends(require_flag("tracker_analytics"))],
    responses={
        404: {"model": ErrorResponse, "description": "The feature is switched off"},
    },
)
def get_bet_analytics(user: CurrentUserDep, db: DbDep, prov: ProvBuildDep) -> BetAnalyticsOut:
    facts = service.load_bet_facts(db, user.id, settled_only=True)
    return checked(prov, analytics.analyze(facts, prov))


# --------------------------------------------------- CSV (bet tags, F15)
_TAGS_ACCESS = require_entitlement("bet_tags")
_CSV_DEPENDENCIES = [
    # The flag first, so a visitor also gets 404 while it is off.
    Depends(require_flag("bet_tags")),
    Depends(_TAGS_ACCESS),
]
#: Built once at import (not inside a signature, which FastAPI evaluates on the first
#: request) and the same callable as the route dependency, so one request reads the plan
#: once.
TagsAccessDep = Annotated[Access, Depends(_TAGS_ACCESS)]


@router.get(
    "/export-csv",
    response_model=BetCsvPageOut,
    operation_id="export_bets_csv",
    summary="Your bets as CSV, with their tags, a page at a time",
    description=(
        "Format `oddvex-bets-csv-1`: one row per bet, the stored values as text, tags in "
        "`tag_1` to `tag_5`, legs in 20 column groups. Bets are in the order they were "
        "placed. The page without `cursor` starts with a byte order mark and the header; "
        "send `next_cursor` back as `cursor` until it is null and join the pages. A text "
        "cell that a spreadsheet would read as a formula is written with a `'` in front. "
        "Pages are separate reads: a bet changed between pages appears in its old or new "
        "form. One export page or import per account at a time (429). Behind the "
        "`bet_tags` flag."
    ),
    responses={
        404: {"model": ErrorResponse, "description": "The feature is switched off"},
        **RATE_LIMIT_RESPONSE,
    },
    dependencies=_CSV_DEPENDENCIES,
)
def export_bets_csv(
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> BetCsvPageOut:
    with user_exclusive(request, "bets_csv", user.id):
        page = csvio.export_page(db, user.id, cursor)
        return BetCsvPageOut(
            format=csvio.FORMAT,
            filename=csvio.FILENAME,
            rows=page.rows,
            next_cursor=page.next_cursor,
            csv=page.text,
        )


@router.post(
    "/import-csv",
    response_model=BetCsvImportOut,
    operation_id="import_bets_csv",
    summary="Import bets and their tags from an OddVex CSV export",
    description=(
        "Takes one part of an `oddvex-bets-csv-1` file (header row first) in a JSON body "
        "under the request size limit; split a larger file at record boundaries and send "
        "each part's `first_row`. All or nothing per part: any problem answers 422 "
        "`csv_invalid` with `details.problems` (`row` in the whole file, `column`, `code`, "
        "`message`; at most 50, `details.more` counts the rest) and nothing is saved. A row "
        "whose bet is already in your account is not changed, but its tags are added to "
        "that bet, so importing the same file again is harmless. Imported bets are recorded "
        "as you exported them; nothing is looked up again. New tags count against your "
        "plan's tags (403 `allowance_reached`) and the 100-tag cap (409); the bet cap is "
        "409 `bet_limit_reached`. One export page or import per account at a time (429). "
        "Behind the `bet_tags` flag."
    ),
    responses={
        403: {"model": ErrorResponse, "description": "`allowance_reached`"},
        404: {"model": ErrorResponse, "description": "The feature is switched off"},
        409: {"model": ErrorResponse, "description": "`bet_limit_reached` or `tag_limit_reached`"},
        **RATE_LIMIT_RESPONSE,
    },
    dependencies=[*_CSV_DEPENDENCIES, _WRITE_LIMIT],
)
def import_bets_csv(
    body: BetCsvImportIn,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
    access: TagsAccessDep,
) -> BetCsvImportOut:
    record = record_for(db, now, settings)
    with user_exclusive(request, "bets_csv", user.id):
        tally = csvio.import_rows(
            db,
            user.id,
            body.csv,
            body.first_row,
            record,
            access,
            settings.max_bets_per_user,
            now,
        )
        out = BetCsvImportOut(
            rows=tally.rows,
            imported=tally.imported,
            duplicates=tally.duplicates,
            tags_created=tally.tags_created,
            tags_linked=tally.tags_linked,
            tags_linked_to_duplicates=tally.tags_linked_to_duplicates,
            tags_skipped_full=tally.tags_skipped_full,
            message=tag_copy.import_summary(
                tally.imported,
                tally.duplicates,
                tally.tags_linked_to_duplicates,
                tally.tags_skipped_full,
            ),
        )
        write_audit(
            db,
            request,
            "bet.import_csv",
            user_id=user.id,
            details={
                "rows": tally.rows,
                "imported": tally.imported,
                "duplicates": tally.duplicates,
                "tags_created": tally.tags_created,
                "tags_linked": tally.tags_linked,
                "tags_skipped_full": tally.tags_skipped_full,
            },
        )
        db.commit()
        return out


@router.post(
    "/auto-settle",
    response_model=AutoSettleOut,
    operation_id="auto_settle_bets",
    summary="Settle your pending bets from final scores",
    description=(
        "Looks at each of your pending bets. A bet is settled when every leg has a "
        "structured selection (`gradeable`) and every leg's event is final: the legs are "
        "graded from the final score and the bet goes through the same settlement as a "
        "manual settle, marked `settled_by: auto`. Other bets are listed in `skipped` with "
        "a reason. Calling this again settles nothing new. Each settled bet also creates a "
        "`bet_settled` notification. One call settles at most 200 bets, oldest first; "
        "when it stops there with pending bets left unexamined, `has_more` is true and "
        "calling again continues; it is false otherwise, and always sent. "
        "Counts towards the per-user write limit, and one account runs one auto-settle at "
        "a time: a call that arrives while another of the same account is still running "
        "is not started (both are 429 `rate_limited` with `Retry-After`)."
    ),
    responses=RATE_LIMIT_RESPONSE,
    dependencies=[_WRITE_LIMIT],
)
def auto_settle_bets(
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    provider: ProviderDep,
    now: NowDep,
    settings: SettingsDep,
    prov: ProvBuildDep,
    dollars: DollarViewDep,
) -> Response:
    record = record_for(db, now, settings)
    with user_exclusive(request, "auto_settle", user.id):
        return _auto_settle(user.id, db, request, provider, record, prov, dollars)


def _auto_settle(
    user_id: str,
    db: Session,
    request: Request,
    provider: SportsDataProvider,
    record: Recorder,
    prov: Provenance,
    dollars: DollarView = DOLLARS_OFF,
) -> Response:
    examined, settled, skipped, has_more = service.auto_settle(db, user_id, provider, record=record)
    now = provider.now()
    for bet in settled:
        write_audit(
            db,
            request,
            "bet.auto_settle",
            user_id=user_id,
            entity_type="bet",
            entity_id=bet.id,
            details={"result": bet.result, "legs": [leg.result for leg in bet.legs]},
        )
        notifications.notify(
            db,
            user_id,
            templates.bet_settled(
                bet_id=bet.id,
                result=bet.result or "",
                stake=bet.stake,
                profit=bet.profit if bet.profit is not None else Decimal(0),
                sportsbook=bet.sportsbook,
            ),
            now=now,
        )
    if settled:
        db.flush()
        notifications.trim(db, user_id)
    out = AutoSettleOut(
        checked=examined,
        settled=[service.bet_out(bet, prov, dollars) for bet in settled],
        skipped=[AutoSettleSkipOut(bet_id=bet_id, reason=reason) for bet_id, reason in skipped],  # type: ignore[arg-type]
        has_more=has_more,
    )
    # Serialised before the commit, so an error here saves nothing.
    body = verified(dollars, checked(prov, out)).model_dump_json()
    db.commit()
    return Response(body, media_type="application/json")


@router.get(
    "/{bet_id}",
    response_model=BetOut,
    operation_id="get_bet",
    summary="One bet",
    responses=NOT_FOUND_RESPONSE,
)
def get_bet(
    bet_id: str, user: CurrentUserDep, db: DbDep, prov: ProvBuildDep, dollars: DollarViewDep
) -> BetOut:
    bet = _owned_bet(db, user.id, bet_id, prov)
    return verified(dollars, checked(prov, service.bet_out(bet, prov, dollars)))


@router.patch(
    "/{bet_id}",
    response_model=BetOut,
    operation_id="update_bet",
    summary="Edit a bet",
    description=(
        "Stake, legs, odds and bet type can only change while the bet is pending. The "
        "changed bet is checked as a whole before anything is saved, with the same rules "
        "as a create (`invalid_decimal_odds`, `odds_out_of_range`, `invalid_stake`, "
        "`payout_out_of_range`, all 422): a refused update changes nothing. Editing never "
        "adds a bet, so it works at the bet cap. Counts towards the per-user write limit "
        "(429 `rate_limited` with `Retry-After`)."
    ),
    responses={**NOT_FOUND_RESPONSE, **_CONFLICT, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def update_bet(
    bet_id: str,
    body: BetUpdate,
    user: CurrentUserDep,
    db: DbDep,
    provider: ProviderDep,
    now: NowDep,
    settings: SettingsDep,
    prov: ProvBuildDep,
    dollars: DollarViewDep,
) -> BetOut:
    record = record_for(db, now, settings)
    bet = _owned_bet(db, user.id, bet_id, prov)
    if body.legs is not None:
        body.legs = service.resolve_structured_legs(body.legs, provider)
    service.update_bet(bet, body, record=record)
    db.flush()
    db.refresh(bet)
    out = verified(dollars, checked(prov, service.bet_out(bet, prov, dollars)))
    db.commit()
    return out


@router.delete(
    "/{bet_id}",
    status_code=204,
    operation_id="delete_bet",
    summary="Delete a bet",
    responses={**NOT_FOUND_RESPONSE, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def delete_bet(bet_id: str, user: CurrentUserDep, db: DbDep, request: Request) -> Response:
    bet = _owned_bet(db, user.id, bet_id)
    db.delete(bet)
    write_audit(db, request, "bet.delete", user_id=user.id, entity_type="bet", entity_id=bet_id)
    db.commit()
    return Response(status_code=204)


@router.post(
    "/{bet_id}/settle",
    response_model=BetOut,
    operation_id="settle_bet",
    summary="Grade a bet",
    description=(
        "Settling an already settled bet overwrites the earlier result (for corrections). "
        "The change is recorded in the audit log. A result whose payout is above "
        "999999999999.99 is refused with 422 `payout_out_of_range` and the bet is left "
        "as it was. Counts towards the per-user write limit (429 `rate_limited` with "
        "`Retry-After`)."
    ),
    responses={**NOT_FOUND_RESPONSE, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def settle_bet(
    bet_id: str,
    body: BetSettleRequest,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    settings: SettingsDep,
    prov: ProvBuildDep,
    dollars: DollarViewDep,
) -> BetOut:
    record = record_for(db, now, settings)
    bet = _owned_bet(db, user.id, bet_id, prov)
    previous = bet.result
    service.settle(bet, body, record=record)
    write_audit(
        db,
        request,
        "bet.settle",
        user_id=user.id,
        entity_type="bet",
        entity_id=bet.id,
        details={"result": bet.result, "previous_result": previous},
    )
    db.flush()
    out = verified(dollars, checked(prov, service.bet_out(bet, prov, dollars)))
    db.commit()
    return out
