"""Which operations carry provenance, and each carrier's bound paths (P0.2).

The bound paths of a carrier are derived from the declarations on its fields
(``x-oddvex-number``) and models (``x-oddvex-subject``): there is no second table. A path is
relative to the carrier, uses ``[*]`` for list elements and never crosses into a nested
carrier, whose own ``provenance`` explains its numbers.
"""

from __future__ import annotations

import functools
import types
import typing
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

#: The operations whose numbers carry provenance (``provenance=true``): the 21 of P0.2
#: and those the feature items add (F01: ``check_bet_slip``; F03: ``get_leak_report``,
#: ``get_leak_report_breakdown`` and P0.1's ``get_bet_placement_prices``; F05:
#: ``get_tax_year_report``; F12: the two open scorecard reads, ``get_scorecard_series``
#: and ``list_scorecard_records``; F14: ``propose_onboarding``; F15: results by tag,
#: ``get_bet_tag_results``).
SCOPE_OPERATIONS: frozenset[str] = frozenset(
    {
        "list_events",
        "get_event",
        "get_event_odds",
        "get_event_line_history",
        "list_value",
        "list_props",
        "get_player_props",
        "get_player",
        "list_bets",
        "create_bet",
        "get_bet",
        "update_bet",
        "settle_bet",
        "auto_settle_bets",
        "get_bet_summary",
        "get_bet_analytics",
        "quant_convert",
        "quant_no_vig",
        "quant_ev",
        "quant_parlay",
        "quant_clv",
        "check_bet_slip",
        # F03: the placement-prices carrier P0.2 handed on, and the Leak Report.
        "get_bet_placement_prices",
        "get_leak_report",
        "get_leak_report_breakdown",
        # F05 records pack: the tax-year report (its estimate is a nested carrier).
        "get_tax_year_report",
        # F12 open scorecards: a series' summary and its records.
        "get_scorecard_series",
        "list_scorecard_records",
        # F14 import-first setup: the proposal (its unit size).
        "propose_onboarding",
        # F15 bet tags: results by tag.
        "get_bet_tag_results",
    }
)

_ACCOUNT = ("none", "Account fields only: token lifetimes and identifiers, no calculation.")
_DATA_RIGHTS = ("none", "Data rights: stored records copied verbatim from the rows, no builder.")
_WATCHLIST = (
    "F07",
    "Not one of the four APIs; it embeds EventSummaryOut, so it only needs the parameter. "
    "F04 left it outside: Tap to Explain adds the parameter with the cards' explanations.",
)
_ALERTS = (
    "F07",
    "Not one of the four APIs; an alert's stored baseline line will get a record as bets do. "
    "F07's build does not explain these; OQ-81 decides which item does.",
)
_NOTIFICATIONS = (
    "F07",
    "Numbers live inside notification text and untyped data, or are tallies. F07's build "
    "does not explain these; OQ-81 decides which item does.",
)
_EXPLAIN = (
    "none",
    "Explains a provenance object: method versions, call indexes and row counts are "
    "identifiers and tallies; every input is the recorded one and the value is the recorded "
    "calls re-run (replay) or the sealed value. No new number.",
)
_STAKE = (
    "F23",
    "Its total is an SQL sum that also decides the reminder notification on bet writes and "
    "sync; moving it would change default reads while the flag is off.",
)
_SYNC = ("none", "Import run tallies and connection settings: counts of rows, no calculation.")
_ADMIN = ("none", "Administrative counts and identifiers: tallies of rows, no calculation.")
_INBOX = (
    "none",
    "Sync inbox (F02): the user's stored bet figures and the sync source's recorded figures "
    "side by side, as stored (stake, payout, profit; no price or probability), and counts of "
    "rows; no calculation. Corrections write payout and profit only through the registered "
    "tracker methods with their record; each OddVex bet links to get_bet, which carries "
    "provenance.",
)
_PROFILE = (
    "P0.4",
    "Profile settings: the unit size the user entered and the document's version counter, "
    "no calculation.",
)
_BET_TAGS = ("none", "Counts of the user's own tags, rules and bets: tallies, no calculation.")
_COMMUNITY = (
    "F38",
    "Community is behind its own flag; pick prices and records are picked up there.",
)

#: Every other operation whose answer holds a number: the backlog item that picks it up
#: (or "none") and why it is not here. The walker test fails on an operation that returns
#: a number and is in neither table.
OUTSIDE_OPERATIONS: dict[str, tuple[str, str]] = {
    "list_players": ("none", "Only shirt numbers, which are identifiers."),
    "register": _ACCOUNT,
    "login": _ACCOUNT,
    "change_password": _ACCOUNT,
    "get_entitlements": ("P0.3", "Plan limits are settings; the entitlements item serves them."),
    "get_organization_entitlements": (
        "P0.3",
        "An organisation's feature limits are catalog settings, not a calculation.",
    ),
    "admin_list_grants": _ADMIN,
    "admin_create_organization": _ADMIN,
    "admin_list_organizations": _ADMIN,
    "get_profile_settings": _PROFILE,
    "update_profile_settings": _PROFILE,
    "get_profile_options": (
        "P0.4",
        "Profile setting bounds (most books held, largest unit size) are catalog settings.",
    ),
    "export_my_data": _DATA_RIGHTS,
    "admin_export_user": _DATA_RIGHTS,
    "list_watchlist": _WATCHLIST,
    "add_watchlist_item": _WATCHLIST,
    "list_watchlist_events": _WATCHLIST,
    "list_alerts": _ALERTS,
    "create_alert": _ALERTS,
    "evaluate_alerts": _ALERTS,
    "update_alert": _ALERTS,
    "list_notifications": _NOTIFICATIONS,
    "get_unread_count": _NOTIFICATIONS,
    "mark_all_notifications_read": _NOTIFICATIONS,
    "get_stake_reminder": _STAKE,
    "update_stake_reminder": _STAKE,
    "list_sync_connections": _SYNC,
    "create_sync_connection": _SYNC,
    "run_sync": _SYNC,
    "list_sync_runs": _SYNC,
    "delete_sync_connection": _SYNC,
    "get_admin_overview": _ADMIN,
    "admin_list_users": _ADMIN,
    "admin_suspend_user": _ADMIN,
    "admin_unsuspend_user": _ADMIN,
    "admin_set_user_plan": _ADMIN,
    "admin_community_overview": _ADMIN,
    "admin_list_reports": _ADMIN,
    "admin_resolve_report": _ADMIN,
    "admin_restore_content": _ADMIN,
    "get_archive_stats": _ADMIN,
    "get_my_profile": _COMMUNITY,
    "upsert_my_profile": _COMMUNITY,
    "get_profile": _COMMUNITY,
    "create_pick": _COMMUNITY,
    "list_picks": _COMMUNITY,
    "get_feed": _COMMUNITY,
    "get_pick": _COMMUNITY,
    "like_pick": _COMMUNITY,
    "unlike_pick": _COMMUNITY,
    "get_leaderboard": _COMMUNITY,
    "get_archived_event_odds": (
        "F34",
        "Archive read behind snapshot_archive; built by the same Board methods, so it only "
        "needs a carrier and the parameter.",
    ),
    "get_archived_player_props": (
        "F34",
        "Archive read behind snapshot_archive; built by the same Board methods, so it only "
        "needs a carrier and the parameter.",
    ),
    "get_sync_inbox": _INBOX,
    "correct_inbox_exception": _INBOX,
    "dismiss_inbox_exception": _INBOX,
    "list_inbox_resolutions": _INBOX,
    "revert_inbox_resolution": _INBOX,
    "confirm_onboarding": (
        "P0.4",
        "Profile settings the user confirmed and the document's version counter, and "
        "watchlist identifiers: no calculation.",
    ),
    "get_today": (
        "F07",
        "Its numbers are embedded BetOut and EventSummaryOut objects built by bet_out and "
        "Board.event_summary through the registered methods, as on their own routes, plus "
        "tallies; Tap to Explain adds the parameter.",
    ),
    "get_records_overview": (
        "none",
        "Records pack: tax years to choose from, counts of stored statement lines and the "
        "import limits; tallies and settings, no calculation.",
    ),
    "read_statement_headers": (
        "none",
        "Records pack: the number of data rows in an uploaded file, a tally.",
    ),
    "import_statement": (
        "none",
        "Records pack: the number of statement lines stored, a tally.",
    ),
    "explain_number": _EXPLAIN,
    "explain_bet_figure": _EXPLAIN,
    "list_why_rules": ("none", "Static text and its version numbers."),
    "list_scorecards": (
        "none",
        "Counts of stored scorecard rows and method versions: tallies and identifiers, no "
        "calculation.",
    ),
    "list_bet_tags": _BET_TAGS,
    "create_bet_tag": _BET_TAGS,
    "rename_bet_tag": _BET_TAGS,
    "create_bet_tag_rule": _BET_TAGS,
    "apply_bet_tag_rule": _BET_TAGS,
    "import_bets_csv": _BET_TAGS,
    "export_bets_csv": (
        "none",
        "A tally of rows; the user's stored values written as CSV text, no calculation.",
    ),
}

BOUND_KINDS = frozenset({"derived", "quoted", "entered", "setting"})
EXEMPT_KINDS = frozenset({"identifier", "tally", "echo"})

#: Object-valued numbers, bound as a whole, and the kind their members declare: a price in
#: four notations, and (F06) a price restated in dollars per $100.
OBJECT_NUMBERS: dict[str, str] = {"PriceOut": "price_member", "DollarsOut": "dollars_member"}

#: Every request option a declaration may depend on (F06: ``dollar_view``).
REQUEST_OPTIONS: frozenset[str] = frozenset({"dollar_view"})


@dataclass(frozen=True, slots=True)
class Bound:
    path: str
    #: ``"number"`` or ``"subject"``.
    role: str
    methods: frozenset[str]
    stored: bool = False
    #: The request option this number exists for (F06), or ``None``: always bound.
    requested: str | None = None
    #: For a subject: the path of the model that declares it (``books[*]`` for
    #: ``books[*].sportsbook.key``), empty at the carrier itself. A subject says what the
    #: numbers under its owner refer to (F07 reads it).
    owner: str = ""


def is_carrier(model: type[BaseModel]) -> bool:
    return "provenance" in model.model_fields


def _unwrap(annotation: Any) -> tuple[Any, int]:
    """The inner type of ``X | None`` and ``list[X]``, and how many list levels."""
    levels = 0
    while True:
        origin = typing.get_origin(annotation)
        if origin in (typing.Union, types.UnionType):
            args = [a for a in typing.get_args(annotation) if a is not type(None)]
            if len(args) != 1:
                return annotation, levels
            annotation = args[0]
        elif origin is list:
            annotation = typing.get_args(annotation)[0]
            levels += 1
        else:
            return annotation, levels


def _model(annotation: Any) -> type[BaseModel] | None:
    return (
        annotation if isinstance(annotation, type) and issubclass(annotation, BaseModel) else None
    )


def number_spec(info: Any) -> dict[str, Any] | None:
    extra = info.json_schema_extra
    return extra.get("x-oddvex-number") if isinstance(extra, dict) else None


def subject_spec(model: type[BaseModel]) -> list[str] | None:
    extra = model.model_config.get("json_schema_extra")
    found = extra.get("x-oddvex-subject") if isinstance(extra, dict) else None
    return [str(path) for path in found] if isinstance(found, list) else None


def _walk(
    model: type[BaseModel], prefix: str, top: bool, options: frozenset[str] = frozenset()
) -> tuple[list[Bound], set[str]]:
    numbers: list[Bound] = []
    nested_subjects: list[Bound] = []
    methods: set[str] = set()
    for name, info in model.model_fields.items():
        if name == "provenance":
            continue
        inner, levels = _unwrap(info.annotation)
        path = prefix + name + "[*]" * levels
        spec = number_spec(info)
        if spec is not None:
            requested = spec.get("requested")
            if spec["kind"] in BOUND_KINDS and (requested is None or requested in options):
                numbers.append(
                    Bound(
                        path,
                        "number",
                        frozenset(spec["methods"]),
                        bool(spec.get("stored")),
                        requested,
                    )
                )
                if requested is None:
                    # A label says what the always-bound numbers refer to; the methods of
                    # an optional number never bind one, so the labels do not change.
                    methods.update(spec["methods"])
            continue
        sub = _model(inner)
        if sub is None or is_carrier(sub):
            continue
        found, found_methods = _walk(sub, path + ".", False, options)
        numbers.extend(b for b in found if b.role == "number")
        nested_subjects.extend(b for b in found if b.role == "subject")
        methods.update(found_methods)
    own = (
        [
            Bound(prefix + p, "subject", frozenset(methods), owner=prefix.removesuffix("."))
            for p in (subject_spec(model) or [])
        ]
        if methods
        else []
    )
    return [*numbers, *own, *nested_subjects], methods


@functools.cache
def bound_paths(model: type[BaseModel], options: frozenset[str] = frozenset()) -> tuple[Bound, ...]:
    """Every bound path of a carrier, numbers and subjects, for a request that asked for
    ``options`` (F06): a number declared for an option is bound only when it is there."""
    found, _ = _walk(model, "", True, options)
    return tuple(found)
