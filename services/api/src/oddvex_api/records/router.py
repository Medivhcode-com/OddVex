"""Records pack routes (F05). Every route answers 404 ``feature_disabled`` while the
``records_pack`` flag is off, before any table is read (a POST body that is not JSON is
refused with 422 first, since FastAPI reads the body before dependencies run); then it
needs a signed-in, non-suspended account. Reading the report, the import and the export need the
``records_pack`` entitlement; the overview and deleting a statement do not (the user
manages their own stored data)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from ..deps import CurrentUserDep, DbDep, NowDep, SettingsDep, write_audit
from ..entitlements.service import require_entitlement
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ApiError, ErrorResponse
from ..flags.service import is_enabled, require_flag
from ..provenance.deps import ProvBuildDep, checked
from ..ratelimit import enforce_user_limit, user_rate_limit
from . import export, limits, service, statements
from .pdf import PacketTooLarge
from .schemas import (
    ExportFormat,
    RecordsExportOut,
    RecordsOverviewOut,
    StatementHeadersIn,
    StatementHeadersOut,
    StatementImportIn,
    StatementOut,
    TaxYearReportOut,
    TimeZone,
)

_RESPONSES: dict[int | str, dict[str, Any]] = {
    **AUTH_ERROR_RESPONSES,
    403: {"model": ErrorResponse, "description": "Your plan does not include the records pack"},
    404: {"model": ErrorResponse, "description": "The feature flag is off, or not found"},
}
_ENTITLED = [Depends(require_entitlement(limits.FEATURE))]
_TZ = Query(description="The time zone whose days and years are counted.")

router = APIRouter(
    prefix="/records",
    tags=["records"],
    responses=_RESPONSES,
    dependencies=[Depends(require_flag(limits.FLAG))],
)


async def _build_slot(request: Request, user: CurrentUserDep) -> AsyncIterator[None]:
    async for _ in service.take_build_slot(request, user.id):
        yield


async def _report_rate(request: Request, user: CurrentUserDep) -> None:
    service.check_report_rate(request, user.id)


#: A report or export build: held until the answer is serialised.
BuildSlotDep = Annotated[None, Depends(_build_slot, scope="function")]


@router.get(
    "",
    response_model=RecordsOverviewOut,
    operation_id="get_records_overview",
    summary="Your imported statements, the tax years you can view and the limits",
)
def get_records_overview(
    user: CurrentUserDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    tz: Annotated[TimeZone, _TZ],
) -> RecordsOverviewOut:
    return service.overview(db, user.id, tz, now, settings.max_body_bytes)


@router.post(
    "/statement-headers",
    response_model=StatementHeadersOut,
    operation_id="read_statement_headers",
    summary="Read the header row of a CSV file, to map its columns",
    dependencies=_ENTITLED,
    responses={422: {"model": ErrorResponse, "description": "The file cannot be read"}},
)
def read_statement_headers(body: StatementHeadersIn) -> StatementHeadersOut:
    return statements.read_headers(body.csv, body.delimiter)


@router.post(
    "/statements",
    response_model=StatementOut,
    status_code=201,
    operation_id="import_statement",
    summary="Import a sportsbook statement or another tracker's CSV",
    description=(
        "One column-mapped CSV format: a header row; dates `iso` (YYYY-MM-DD) or `us` "
        "(M/D/YYYY); a profit column, or stake and payout columns. All or nothing: one row "
        "that cannot be read refuses the file (422 `statement_invalid`). A sportsbook can "
        "be covered by one statement at a time on any date (409 `statement_overlaps`). "
        "At most 60,000 characters of CSV and a 64 KiB request: split a longer file by "
        "month. Your bets are never changed by an import."
    ),
    dependencies=[*_ENTITLED, Depends(user_rate_limit("writes"))],
    responses={
        409: {"model": ErrorResponse, "description": "A limit is reached, or periods overlap"},
        422: {"model": ErrorResponse, "description": "The file cannot be read"},
        **RATE_LIMIT_RESPONSE,
    },
)
def import_statement(
    body: StatementImportIn, user: CurrentUserDep, db: DbDep, now: NowDep, request: Request
) -> StatementOut:
    return statements.import_statement(db, request, user.id, body, now.date())


@router.delete(
    "/statements/{statement_id}",
    status_code=204,
    operation_id="delete_statement",
    summary="Delete an imported statement and its lines",
    dependencies=[Depends(user_rate_limit("writes"))],
    responses=RATE_LIMIT_RESPONSE,
)
def delete_statement(
    statement_id: str, user: CurrentUserDep, db: DbDep, request: Request
) -> Response:
    statements.delete_statement(db, request, user.id, statement_id)
    return Response(status_code=204)


@router.get(
    "/tax-years/{tax_year}",
    response_model=TaxYearReportOut,
    operation_id="get_tax_year_report",
    summary="Winnings and losses of a tax year by sportsbook and day, with reconciliation",
    description=(
        "Computed from your settled bets and imported statements by `records.tax_year` "
        "(and `records.loss_estimate` while the `tax_estimate` flag is on). Exact to the "
        "cent. 422 `too_many_sportsbooks` above 60 sportsbooks in one year. At most 6 a "
        "minute per user (429 `rate_limited`)."
    ),
    dependencies=[*_ENTITLED, Depends(_report_rate)],
    responses={
        422: {"model": ErrorResponse, "description": "Year out of range, or too large"},
        **RATE_LIMIT_RESPONSE,
    },
)
def get_tax_year_report(
    tax_year: int,
    user: CurrentUserDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    tz: Annotated[TimeZone, _TZ],
    slot: BuildSlotDep,
    prov: ProvBuildDep,
) -> TaxYearReportOut:
    service.check_tax_year(tax_year, now, tz)
    built = service.build_report(
        db,
        user.id,
        tax_year,
        tz,
        now,
        estimate_on=is_enabled(db, limits.ESTIMATE_FLAG, settings),
        prov=prov,
    )
    return checked(prov, built.report)


@router.get(
    "/tax-years/{tax_year}/export",
    response_model=RecordsExportOut,
    operation_id="export_tax_year",
    summary="Download the preparer packet: PDF, days CSV or wagers CSV",
    description=(
        "Counts toward the `export` allowance (10 an hour per user, shared with the "
        "account export) once the build slot is taken and the year is accepted: a 429 "
        "`records_busy` or a 422 `tax_year_out_of_range` uses none of it."
    ),
    dependencies=_ENTITLED,
    responses={
        422: {"model": ErrorResponse, "description": "Year out of range, or too large"},
        **RATE_LIMIT_RESPONSE,
    },
)
def export_tax_year(
    tax_year: int,
    user: CurrentUserDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    request: Request,
    tz: Annotated[TimeZone, _TZ],
    format: Annotated[ExportFormat, Query(description="pdf, csv_days or csv_wagers.")],
    slot: BuildSlotDep,
) -> RecordsExportOut:
    service.check_tax_year(tax_year, now, tz)
    # Called here, not as a dependency: a request refused for want of a build slot or for
    # its year does not use up one of the user's hourly exports.
    enforce_user_limit(request, "export", user.id)
    built = service.build_report(
        db,
        user.id,
        tax_year,
        tz,
        now,
        estimate_on=is_enabled(db, limits.ESTIMATE_FLAG, settings),
    )
    try:
        out = export.export_file(built, format)
    except PacketTooLarge:
        raise ApiError(
            422,
            "packet_too_large",
            "This year has more lines than one PDF can hold. Download the CSV instead.",
            details={"max_pages": limits.MAX_PDF_PAGES},
        ) from None
    write_audit(
        db,
        request,
        "records.export",
        user_id=user.id,
        entity_type="records_tax_year",
        entity_id=str(tax_year),
        details={"format": format, "time_zone": tz},
    )
    db.commit()
    return out
