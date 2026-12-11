"""Every sentence Import-First Setup (F14) sends to a user. Plain and factual; the copy
guard scans this module."""

from __future__ import annotations

STATE_NOT_DERIVABLE = (
    "OddVex does not work out your state from your bets. Choose it yourself, or leave it unknown."
)
UNIT_SIZE_METHOD = (
    "The middle stake of the bets counted (the average of the two middle stakes when the "
    "count is even), rounded to the cent. Your usual stake, not a limit or a recommendation."
)
UNIT_SIZE_WHOLE_CENTS = (
    "The unit size must be in whole cents (at most two decimals), between {min} and {max}."
)
NOTHING_TO_CONFIRM = "Choose at least one setting, sportsbook or team to save."
TOO_MANY_BOOKS = (
    "A profile holds at most {max_books} sportsbooks, counting any OddVex no longer lists."
)
WATCHLIST_FULL = "A watchlist holds at most {max_items} items. Remove one to add another."
