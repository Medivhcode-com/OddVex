"""The plain sentence for each reason a leg is not priced (F01). The clients show these
and hold no copy of their own; the copy guard scans this file."""

from __future__ import annotations

REASON_TEXT: dict[str, str] = {
    "two_prices": "This line has more than one price, so OddVex cannot tell which one you took.",
    "market_not_supported": (
        "OddVex cannot price this kind of bet here yet: player props, periods, team totals, "
        "futures, live bets and special markets such as draw no bet or overtime."
    ),
    "ambiguous_team": (
        "This line names a team OddVex cannot tell apart from another, or more than two teams."
    ),
    "unparsed": (
        "OddVex could not read every word of this line, so it does not guess the bet. Write "
        'one bet per line, for example "Harbor City Tides -3.5 -110 vs Ironvale Anvils".'
    ),
    "needs_both_teams": (
        'For a total or a draw, name both teams, for example "Tides/Anvils Over 221.5".'
    ),
    "no_team_found": "OddVex found no team it knows on this line.",
    "no_market": (
        "OddVex cannot tell the bet type. Add the price, or ML for a moneyline, for example "
        '"Harbor City Tides ML -110".'
    ),
    "no_selection": (
        "This line names two teams but not which one you picked. Put the price or ML right "
        "after your team."
    ),
    "no_event_found": "OddVex found no game between these teams.",
    "ambiguous_event": (
        "This team has more than one game OddVex knows of. Name the opponent too, for "
        'example "Tides ML -110 (vs Anvils)".'
    ),
    "market_not_offered": "This game has no such market.",
    "event_finished": "This game has finished, so there are no current prices for it.",
    "same_game": (
        "This leg is from the same game as another leg. OddVex cannot price same-game legs yet."
    ),
    "same_game_unknown": (
        "OddVex could not tell which game another leg of this slip is from, so it may be this "
        "leg's game. OddVex cannot price same-game legs yet."
    ),
    "archive_unavailable": (
        "Prices as of the time you placed a bet are not available right now. Check again "
        "without the time to compare with current prices."
    ),
    "not_captured": "OddVex has no prices recorded for this game at the time you placed this bet.",
    "archive_gap": "OddVex has no prices recorded close enough to the time you placed this bet.",
    "archive_pruned": "OddVex no longer keeps every price from the time you placed this bet.",
    "line_not_offered": "No sportsbook OddVex follows offers this line.",
    "stale_quotes": "The prices for this line are out of date, so OddVex does not compare them.",
    "no_usable_quote": "No sportsbook OddVex follows has an open price for this market.",
    "inconsistent_market": (
        "The sportsbooks quote this market in different ways, so OddVex cannot combine them."
    ),
    "too_few_books": "Fewer than 3 sportsbooks quote this line, too few for a fair price.",
    "out_of_range": "The fair price for this leg is outside the range OddVex shows.",
}

#: Why a slip has no combined price.
COMBINED_REASON_TEXT: dict[str, str] = {
    "leg_cannot_price": "At least one leg cannot be priced, so the legs are not combined.",
    "same_game": (
        "Two or more legs may be from the same game. OddVex cannot price same-game legs yet."
    ),
    "out_of_range": "The combined fair price is outside the range OddVex shows.",
    "legs_differ": (
        "The slip shows a different number of legs than OddVex read, so it does not combine "
        "them. Check that every leg is on its own line."
    ),
}

METHOD = (
    "Fair price: the average no-vig probability of the open, up-to-date sportsbooks quoting "
    "the same line (at least 3), shown as a price. Cost per $100: what the offered price "
    "gives up per $100 staked if that average were the true probability. A parlay's fair "
    "price multiplies its legs' fair probabilities and is given only for legs in different "
    "games."
)
CAVEAT = (
    "The fair price is a consensus estimate from sportsbook prices, not a prediction. It "
    "can be wrong, and prices move."
)


def reason_text(code: str | None) -> str | None:
    return None if code is None else REASON_TEXT[code]


def combined_reason_text(code: str | None) -> str | None:
    return None if code is None else COMBINED_REASON_TEXT[code]
