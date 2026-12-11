"""Which operations restate their prices in dollars (F06), and which do not and why.

``tests/test_dollar_view_scope.py`` fails on an operation whose answer can hold a price
(a ``PriceOut``) and that is in neither table, on an operation listed here that holds no
price, and on a dollar operation that does not take the ``dollar_view`` parameter.
"""

from __future__ import annotations

#: The 18 operations of the odds, value, prop, tracker and calculator screens.
DOLLAR_OPERATIONS: frozenset[str] = frozenset(
    {
        "list_events",
        "get_event",
        "get_event_odds",
        "get_player",
        "get_player_props",
        "list_props",
        "list_value",
        "list_bets",
        "get_bet",
        "create_bet",
        "update_bet",
        "settle_bet",
        "auto_settle_bets",
        "quant_convert",
        "quant_no_vig",
        "quant_ev",
        "quant_parlay",
        "quant_clv",
    }
)

_CHART = ("none", "A line-history chart: its points stay in the odds format (OQ-19, OQ-77).")
_WATCHLIST = (
    "F04",
    "Not one of the five screens; it embeds event summaries without the parameter (OQ-77).",
)
_ALERTS = ("none", "Alert rules and their prices keep the odds format (OQ-77).")
_COMMUNITY = ("F38", "Community is behind its own flag; its pick prices keep the odds format.")
_DATA_RIGHTS = (
    "none",
    "The account export is a copy of the stored records, the same whatever the profile says.",
)
_ARCHIVE = ("F34", "Archive reads keep the odds format (OQ-77).")
_EXPLAIN = (
    "none",
    "Tap to Explain (F07) explains one figure as its record gives it: a price in an explanation "
    "is a recorded input or the figure re-run, never restated in dollars. A figure's dollars are "
    "explained from the answer that carries them.",
)

#: Operations whose answer can hold a price but that are not Dollar View screens: the
#: backlog item that may pick them up (or "none") and why.
DOLLAR_EXEMPT_OPERATIONS: dict[str, tuple[str, str]] = {
    "get_event_line_history": _CHART,
    "get_bet_analytics": (
        "none",
        "`average_odds` is the mean of the user's own prices, not a price anyone offered (OQ-77).",
    ),
    "list_watchlist": _WATCHLIST,
    "add_watchlist_item": _WATCHLIST,
    "list_watchlist_events": _WATCHLIST,
    "list_alerts": _ALERTS,
    "create_alert": _ALERTS,
    "update_alert": _ALERTS,
    "get_my_profile": _COMMUNITY,
    "upsert_my_profile": _COMMUNITY,
    "get_profile": _COMMUNITY,
    "get_leaderboard": _COMMUNITY,
    "create_pick": _COMMUNITY,
    "list_picks": _COMMUNITY,
    "get_feed": _COMMUNITY,
    "get_pick": _COMMUNITY,
    "get_archived_event_odds": _ARCHIVE,
    "get_archived_player_props": _ARCHIVE,
    "export_my_data": _DATA_RIGHTS,
    "admin_export_user": _DATA_RIGHTS,
    "get_bet_placement_prices": (
        "F03",
        "Placement prices from the archive, shown by no screen; the Leak Report picks them up.",
    ),
    # Operations of the items merged before F06, none of them one of the five screens.
    "check_bet_slip": (
        "F01",
        "Check My Bet is not one of the five screens: it states its own fair price and cost per "
        "$100 for the slip (OQ-54), and its prices keep the odds format (OQ-77).",
    ),
    "get_leak_report_breakdown": (
        "F03",
        "The Leak Report is not one of the five screens: its per-bet prices from the archive "
        "keep the odds format, beside its own dollar figures (OQ-77).",
    ),
    "get_today": (
        "F04",
        "Today is not one of the five screens; its cards embed event summaries and bets "
        "without the parameter, as the watchlist does (OQ-77).",
    ),
    # F07, merged after F06.
    "explain_number": _EXPLAIN,
    "explain_bet_figure": _EXPLAIN,
    # F12, merged after F06.
    "list_scorecard_records": (
        "F12",
        "Open scorecards are not one of the five screens: each public record keeps the price "
        "the value screen flagged, from the archive, in the odds format (OQ-77).",
    ),
}
