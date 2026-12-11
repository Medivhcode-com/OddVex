"""The values a profile setting can take, and the limits.

State codes and names are public facts (USPS abbreviations), not sample data. The list
is the 50 states and the District of Columbia; ``unknown`` is a stored value of its own
and never stands for a state.
"""

from __future__ import annotations

from typing import Final, Literal, get_args

#: The feature flag every route and both state and books readers are behind.
FLAG = "profile_settings"
#: The flag of the Dollar View setting (F06): while off, the profile has no such key.
DOLLAR_VIEW_FLAG = "dollar_view"

UNKNOWN_STATE: Final = "unknown"

StateCode = Literal[
    "unknown",
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN",
    "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
    "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VT", "VA", "WA", "WV", "WI", "WY",
]  # fmt: skip

#: Code to name, in the order the options route lists them (by name).
US_STATES: dict[str, str] = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}

OddsFormatName = Literal["american", "decimal", "implied_probability"]
ODDS_FORMATS: tuple[str, ...] = get_args(OddsFormatName)
DEFAULT_ODDS_FORMAT: Final = "american"

#: ``clear`` is F08's Clear Mode. It is accepted and answered only while
#: ``profile.display.clear_mode_allowed`` says so; otherwise it reads as ``standard``.
DisplayModeName = Literal["standard", "clear"]
DISPLAY_MODES: tuple[str, ...] = get_args(DisplayModeName)
DEFAULT_DISPLAY_MODE: Final = "standard"
CLEAR_MODE: Final = "clear"
#: The flag and the entitlement feature of Clear Mode (F08), both ``clear_mode``.
CLEAR_MODE_FLAG: Final = "clear_mode"
CLEAR_MODE_FEATURE: Final = "clear_mode"

QuietSource = Literal["user", "plan"]
#: In the order the reader names a source when both are in effect: the user's own first.
QUIET_SOURCES: tuple[QuietSource, ...] = ("user", "plan")

PlanMode = Literal["off", "on"]
PLAN_MODES: tuple[str, ...] = get_args(PlanMode)

#: Most sportsbooks a profile holds; the same number the placement join accepts.
MAX_BOOKS_HELD = 20
#: Longest sportsbook key the request body accepts. Bounds the request and the error
#: that echoes unknown keys; a stored key always equals a key of the data provider.
MAX_BOOK_KEY_LENGTH = 64
#: Largest unit size, in US dollars.
MAX_UNIT_SIZE = 1_000_000
