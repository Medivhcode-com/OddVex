"""Tap to Explain routes (F07), behind the ``tap_to_explain`` flag.

``POST /v1/explain`` explains a figure from the provenance the caller already holds (the
odds, value, prop screens and the calculators), and only provenance this API issued (its
``tag``). ``POST /v1/bets/explain`` rebuilds the bet, the summary or the analytics with
the builders of the routes that show them, so the whole-account provenance is never sent.
``GET /v1/explain/why`` serves the static "why is this here" rules. Nothing is stored.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic_core import PydanticSerializationError
from sqlalchemy.orm import Session

from ..bets import analytics, service
from ..bets.router import _owned_bet
from ..bettags import results as tag_results
from ..deps import (
    CurrentUserDep,
    DbDep,
    NowDep,
    ProviderDep,
    QuietOptionalUserDep,
    SettingsDep,
    ViewerDep,
)
from ..entitlements.service import Entitlements, EntitlementsDep, entitlements_of
from ..errors import ApiError, ErrorResponse
from ..flags.service import is_enabled, require_flag
from ..provenance import tag as provenance_tag
from ..provenance.collector import WHOLE_ACCOUNT_PROVENANCE_BYTES, Collector
from ..provenance.deps import acquire_build_slot
from ..provenance.schemas import ProvenanceOut
from ..ratelimit import rate_limit
from ..suppression.verdict import SUPPRESSED_CODE, SUPPRESSED_MESSAGE
from . import build as builder
from . import presenters, why
from .carriers import carrier_models
from .schemas import BetExplainRequest, ExplainRequest, ExplanationOut, WhyCatalogOut, WhyRuleOut

FLAG = "tap_to_explain"
FEATURE = "tap_to_explain"

router = APIRouter(tags=["explain"])
_log = logging.getLogger("oddvex.explain")

_RATE = Depends(rate_limit("explain"))
_FLAG = Depends(require_flag(FLAG))

_ERRORS: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorResponse, "description": "Your plan does not include this feature"},
    404: {"model": ErrorResponse, "description": "The feature is switched off"},
    409: {
        "model": ErrorResponse,
        "description": (
            "`explanation_mismatch`: the figure does not match its record; `suppressed`: "
            "the record holds current market data and Quiet Mode is on."
        ),
    },
    422: {
        "model": ErrorResponse,
        "description": (
            "`unverified_provenance`, `record_too_large`, `unknown_path`, `invalid_provenance`, "
            "`unknown_method` or a validation error."
        ),
    },
    429: {"model": ErrorResponse, "description": "`rate_limited` or `provenance_busy`"},
}


async def _build_slot(request: Request) -> AsyncIterator[None]:
    async with acquire_build_slot(request):
        yield


#: One of P0.2's ``provenance_builds_at_once`` slots, released once the answer is
#: serialised.
SlotDep = Annotated[None, Depends(_build_slot, scope="function")]


def _raise(error: builder.ExplainError) -> ApiError:
    return ApiError(error.status, error.code, error.message)


def _book_names(provider: Any) -> dict[str, str]:
    return {book.key: book.name for book in provider.list_sportsbooks()}


def _unverified() -> ApiError:
    return ApiError(
        422,
        "unverified_provenance",
        "This figure's record could not be checked. Refresh the screen to explain it.",
    )


def _too_large() -> ApiError:
    return ApiError(
        422,
        "record_too_large",
        "This figure's record holds too much data to explain here.",
    )


#: What a malformed posted record can raise while it is put in canonical form: nested too
#: deeply to serialise, a number that is not finite, a value of the wrong type.
_MALFORMED = (ValueError, TypeError, RecursionError, PydanticSerializationError)


def _issued(
    provenance: ProvenanceOut, models: dict[str, Any], settings: Any, provider: Any
) -> bool:
    """Whether the posted record is one this API issued, unchanged (its tag verifies).
    A record that cannot even be put in its canonical form is not one this API issued:
    it is refused like any other unverified record (logged at info), never answered with
    a 500. Any other error while checking is a fault of this server, not of the record:
    still refused, never a 500, but logged at warning with its traceback."""
    if provenance.carrier is None or provenance.tag is None or provenance.carrier not in models:
        return False
    try:
        return provenance_tag.verify(
            provenance_tag.key_from(settings.jwt_secret),
            provider.data_mode,
            provenance.carrier,
            provenance.model_dump(mode="json"),
            provenance.tag,
        )
    except _MALFORMED as error:
        _log.info("explain_unverifiable", extra={"error": type(error).__name__})
        return False
    except Exception as error:  # a posted record never gives a 500
        _log.warning(
            "explain_tag_check_failed", extra={"error": type(error).__name__}, exc_info=True
        )
        return False


def _untagged_for_size(provenance: ProvenanceOut, settings: Any) -> bool:
    """Whether an untagged record is one the tagger left untagged for its size (over
    ``tag.largest_taggable``): refreshing the screen cannot make it explainable, so it is
    refused with its own code rather than as unverified. The size is the encoding the
    tagger measured (``carrier`` and ``tag`` are absent from it)."""
    if provenance.tag is not None:
        return False
    try:
        size = len(provenance.__pydantic_serializer__.to_json(provenance))
    except _MALFORMED:
        return False
    return size > provenance_tag.largest_taggable(settings.max_explain_body_bytes)


def _holds_market(provenance: ProvenanceOut) -> bool:
    return any(
        provenance.inputs.get(name)
        for name in presenters.MARKET_INPUTS
        if name in provenance.inputs
    )


@router.post(
    "/explain",
    response_model=ExplanationOut,
    operation_id="explain_number",
    summary="Explain one figure from its provenance",
    description=(
        "Send the `provenance` member of the object holding a figure, exactly as this API "
        "returned it with `provenance=true` (its `carrier` and `tag` included), the "
        "figure's `path` and the value the screen shows. The answer gives the method, "
        "version, two plain lines, the formula, the recorded inputs written verbatim, the "
        "data time and the source books. Its figure is the record re-run, and the answer "
        "is 409 `explanation_mismatch` unless it equals `shown` exactly. A record the API "
        "left untagged because it is too large to post back is 422 `record_too_large`. "
        "Public; behind the `tap_to_explain` flag (which needs `calculation_provenance`); "
        "rate limited per address; at most 128 KiB of body."
    ),
    responses=_ERRORS,
    dependencies=[_RATE, _FLAG],
)
def explain_number(
    body: ExplainRequest,
    viewer: ViewerDep,
    user: QuietOptionalUserDep,
    db: DbDep,
    settings: SettingsDep,
    provider: ProviderDep,
    now: NowDep,
    _slot: SlotDep,
) -> ExplanationOut:
    entitlements_of(db, user, now, settings).require_open(FEATURE)
    provenance = body.provenance
    # P0.6 first: a suppressed viewer gets no explanation of current market data, before
    # the tag is checked or anything is re-run.
    if viewer.suppressed and _holds_market(provenance):
        raise ApiError(409, SUPPRESSED_CODE, SUPPRESSED_MESSAGE)
    models = carrier_models()
    if provenance.carrier is None or not _issued(provenance, models, settings, provider):
        if _untagged_for_size(provenance, settings):
            raise _too_large()
        raise _unverified()
    try:
        return builder.build(
            provenance,
            models[provenance.carrier],
            body.path,
            body.shown,
            book_names=_book_names(provider),
            data_mode=provider.data_mode,
            include_record=body.include_record,
        )
    except builder.ExplainError as error:
        raise _raise(error) from None


def _bet_source(
    body: BetExplainRequest,
    db: Session,
    user_id: str,
    collector: Collector,
    settings: Any,
    ent: Entitlements | None = None,
) -> Any:
    """The sealed answer of the route that shows the figure, built as that route builds it."""
    if body.source == "bet":
        assert body.bet_id is not None
        return service.bet_out(_owned_bet(db, user_id, body.bet_id, collector), collector)
    if body.source == "summary":
        return service.summarize(service.load_bet_facts(db, user_id), collector)
    if body.source == "tag_results":
        # Bet tags (F15): rebuilt by the results builder, behind its flag and feature.
        if not is_enabled(db, "bet_tags", settings):
            raise ApiError(
                404,
                "feature_disabled",
                "This feature is not available",
                details={"flag": "bet_tags"},
            )
        if ent is not None:
            ent.require("bet_tags.results")
        return tag_results.tag_results(db, user_id, collector.now, collector)
    if not is_enabled(db, "tracker_analytics", settings):
        raise ApiError(
            404,
            "feature_disabled",
            "This feature is not available",
            details={"flag": "tracker_analytics"},
        )
    return analytics.analyze(service.load_bet_facts(db, user_id, settled_only=True), collector)


@router.post(
    "/bets/explain",
    response_model=ExplanationOut,
    operation_id="explain_bet_figure",
    summary="Explain one figure of your bets",
    description=(
        "Explains a figure of one of your bets (`source: bet` with `bet_id`), of the bet "
        "summary or of the analytics. The server rebuilds that answer from your account "
        "with the builder of the route that shows it, and the answer is 409 "
        "`explanation_mismatch` when the figure there differs from `shown` (your account "
        "changed since the screen loaded). At most 100 rows per input are listed. With "
        "`include_record` the answer's `record` is the figure's whole record and is not "
        "capped: for the summary or the analytics it holds one fact per bet, megabytes for "
        "a large account (the clients never ask for it). The body limit fits a whole "
        "plotted series of an account at the bet limit as `shown`. Behind the "
        "`tap_to_explain` flag; rate limited per address."
    ),
    tags=["bets"],
    responses={**_ERRORS, 401: {"model": ErrorResponse, "description": "Not signed in"}},
    dependencies=[_RATE, _FLAG],
)
def explain_bet_figure(
    body: BetExplainRequest,
    user: CurrentUserDep,
    ent: EntitlementsDep,
    db: DbDep,
    settings: SettingsDep,
    provider: ProviderDep,
    now: NowDep,
    response: Response,
    _slot: SlotDep,
) -> ExplanationOut:
    ent.require_open(FEATURE)
    response.headers["Cache-Control"] = "no-store"
    collector = Collector(now, WHOLE_ACCOUNT_PROVENANCE_BYTES, "explain_bet_figure")
    sealed = _bet_source(body, db, user.id, collector, settings, ent)
    provenance = sealed.provenance
    assert provenance is not None
    try:
        return builder.build(
            provenance,
            type(sealed),
            body.path,
            body.shown,
            book_names=_book_names(provider),
            data_mode=provider.data_mode,
            body=sealed.model_dump(mode="json", exclude={"provenance"}),
            include_record=body.include_record,
        )
    except builder.ExplainError as error:
        raise _raise(error) from None


@router.get(
    "/explain/why",
    response_model=WhyCatalogOut,
    operation_id="list_why_rules",
    summary="The 'why is this here' rules",
    description=(
        "The reviewed static text behind each 'why is this here' link: `value.row` and "
        "`notification.<kind>`. Behind the `tap_to_explain` flag."
    ),
    responses={404: _ERRORS[404]},
    dependencies=[_RATE, _FLAG],
)
def list_why_rules(response: Response) -> WhyCatalogOut:
    response.headers["Cache-Control"] = "public, max-age=300"
    return WhyCatalogOut(
        rules=[
            WhyRuleOut(key=key, version=rule.version, title=rule.title, summary=list(rule.summary))
            for key, rule in sorted(why.RULES.items())
        ]
    )
