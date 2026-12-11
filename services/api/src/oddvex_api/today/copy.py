"""Every sentence a Today card shows (F04).

Plain sentences with no numbers and no times: the clients print times, prices and
amounts from the card's structured fields. Nothing here invites a bet (hard rule 4).
"""

from __future__ import annotations

NOTHING_NEEDS_ATTENTION = "Nothing needs your attention right now."

SETTLEMENT: dict[str, tuple[str, str]] = {
    "ready_to_grade": (
        "Ready to settle",
        "Every game in this bet has finished. Auto-settle in the tracker can grade it.",
    ),
    "manual_result_required": (
        "Needs your result",
        "OddVex cannot work out the payout of this bet. Enter the result from your sportsbook.",
    ),
    "event_unavailable": (
        "Settle by hand",
        "The data provider no longer lists a game in this bet. Enter the result from your "
        "sportsbook.",
    ),
    "open_over_a_day": (
        "Still open",
        "OddVex cannot grade this bet. Settle it when you know the result.",
    ),
}

OPEN_BETS = ("Open bets", "Bets waiting on a result.")

STAKE_REMINDER = (
    "Weekly staking reminder",
    "Your stakes this week have reached the reminder amount you set.",
)

WATCHLIST_GAME: dict[str, tuple[str, str]] = {
    "live": ("In progress", "A game you follow is under way."),
    "starts_soon": ("Starting soon", "A game you follow starts within 12 hours."),
}

ALERT_REACHED: dict[str, tuple[str, str]] = {
    "price_at_least": ("Price alert reached", "The best price reached the number you set."),
    "line_move": ("Line moved", "The line moved by at least the amount you set."),
}

LAST_RESEARCH_TITLE = "Pick up where you left off"
