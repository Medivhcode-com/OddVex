"""The reviewed static texts of explanations (F07).

For every output of every registered ``(method, version)``: a short name, two plain lines
and a formula. An explanation shows the text of the version its call records, never the
current one. A test fails while any registered output lacks a text or a text names an
output that is not registered, so a method or version added later (F01 to F06 and on)
fails closed until its texts are written here (see ``docs/features/p0-2.md``, "How to bump
a method version"). Texts hold no number of the market and no figure of their own.

Wording rules (tested): each line at most 160 characters, sentence case, ending with a
full stop, no exclamation mark. A past hit rate is never called a chance of a future
outcome (constitution 2.4). Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Text:
    name: str
    summary: tuple[str, str]
    formula: str


def _t(name: str, one: str, two: str, formula: str) -> Text:
    return Text(name, (one, two), formula)


_AMERICAN = (
    "Implied probability of American odds: 100 / (odds + 100) for plus odds, "
    "-odds / (-odds + 100) for minus odds."
)
_FRESH = (
    "A book counts when its quote is open and was updated within the stale limit of the "
    "game's status."
)
_LABEL = "A label from the data, shown as given."

# ------------------------------------------------------------------ the market
_EVENT_SCORE = {
    side: _t(
        f"{side.capitalize()} score",
        f"The {side} team's score as the data provider reports it.",
        "Before the game starts there is no score, so it is shown as empty.",
        "Score = the provider's score, shown as given; nothing is calculated.",
    )
    for side in ("home", "away")
}

_BEST_MONEYLINE = {
    **{
        side: _t(
            f"Best {side} moneyline",
            f"The highest {side} moneyline price among books that quote every side and are "
            "open and not stale.",
            "If two books offer the same price, the first book in the provider's order is "
            "shown. A finished game shows none.",
            "Best price = the maximum of the qualifying books' prices for this side. " + _FRESH,
        )
        for side in ("home", "away", "draw")
    },
    **{
        f"{side}_book": _t(
            f"Book with the best {side} price",
            f"The sportsbook that offers the best {side} moneyline price.",
            "On a tie it is the first of the tied books in the provider's order.",
            "Book = the first book whose price equals the best price. " + _FRESH,
        )
        for side in ("home", "away", "draw")
    },
}

_STALE_AFTER = {
    "stale_after_seconds": _t(
        "Stale limit",
        "How old a book's quote may be, in seconds, before it is treated as stale.",
        "It is a fixed setting that depends on whether the game is upcoming or in progress.",
        "Stale limit = the configured number of seconds for the game's status.",
    )
}

_BOOK_ROWS = {
    "book_keys": _t("Sportsbook", "The sportsbook this row is for.", _LABEL, "Book = as given."),
    "stale": _t(
        "Stale",
        "Whether this book's quote is older than the stale limit for the game's status.",
        "A stale quote is shown but never counts as a best price or in the consensus.",
        "Stale = time of the calculation - quote's update time > stale limit.",
    ),
    "outcome_keys": _t(
        "Outcome",
        "The outcome this price is for, such as home or away.",
        _LABEL,
        "Outcome = as given.",
    ),
    "is_best": _t(
        "Best price mark",
        "Whether this price is the highest among open, non-stale books on the consensus line.",
        "Several books can share the mark when they offer the same best price.",
        "Best = this price equals the maximum price of the qualifying books. " + _FRESH,
    ),
    "lines": _t(
        "Line",
        "The point spread or total this book quotes for the outcome.",
        "It is shown as the book gives it. A moneyline has no line.",
        "Line = the book's line, shown as given.",
    ),
    "prices": _t(
        "Price",
        "The price this book quotes for the outcome, in every odds format.",
        "It is the book's own price, shown as given and converted to the other formats.",
        "Decimal = 1 + odds / 100 for plus odds and 1 + 100 / -odds for minus odds. " + _AMERICAN,
    ),
}

_CONSENSUS_LINE = {
    "line": _t(
        "Consensus line",
        "The line quoted by the most open, non-stale books.",
        "A tie goes to the line nearest the median, then the lower one. A moneyline has none.",
        "Consensus line = the most common line among the qualifying books. " + _FRESH,
    )
}

_CONSENSUS_PROBABILITY = {
    "books_used": _t(
        "Books in the consensus",
        "How many books' prices went into the consensus probability.",
        "Only open, non-stale books quoting every outcome on the consensus line count.",
        "Books used = the number of qualifying books. " + _FRESH,
    ),
    "outcome_keys": _t(
        "Outcome", "The outcome this probability is for.", _LABEL, "Outcome = as given."
    ),
    "probabilities": _t(
        "Consensus no-vig probability",
        "The average of each counted book's probability for this outcome with its margin removed.",
        "It describes the market's prices, not what will happen in the game.",
        "For each book: no-vig probability = implied probability / sum of the book's implied "
        "probabilities. Consensus = mean over the books used, rounded to 6 places. " + _AMERICAN,
    ),
}

_HOLD = {
    "book_keys": _t("Sportsbook", "The sportsbook this hold is for.", _LABEL, "Book = as given."),
    "holds": _t(
        "Hold",
        "The share of all money staked that this book keeps if bets come in proportion to its "
        "prices.",
        "It uses this book's own prices only, so it says nothing about which side will win.",
        "Hold = 1 - 1 / (sum of the implied probability of every outcome), rounded to 6 places. "
        + _AMERICAN,
    ),
}

_BEST_PRICES = {
    "outcome_keys": _t(
        "Outcome", "The outcome this best price is for.", _LABEL, "Outcome = as given."
    ),
    "book_keys": _t(
        "Book with the best price",
        "The sportsbook that offers the best price for this outcome.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first qualifying book whose price equals the best price. " + _FRESH,
    ),
    "prices": _t(
        "Best price",
        "The highest price for this outcome among open, non-stale books on the consensus line.",
        "Compare it with each book's own price in the table above.",
        "Best price = the maximum of the qualifying books' prices. " + _FRESH,
    ),
    "lines": _t(
        "Line of the best price",
        "The line the best price is quoted on: the consensus line.",
        "A moneyline has no line.",
        "Line = the consensus line, shown as given.",
    ),
}

_HISTORY = {
    "book_keys": _t("Sportsbook", "The sportsbook this line is for.", _LABEL, "Book = as given."),
    "outcome_keys": _t("Outcome", "The outcome this line is for.", _LABEL, "Outcome = as given."),
    "timestamps": _t(
        "Time of the price",
        "When the data provider recorded this price.",
        "Points are shown in the order they were recorded.",
        "Time = as recorded.",
    ),
    "lines": _t(
        "Recorded line",
        "The line this book quoted at that time.",
        "It is shown as recorded. A moneyline has no line.",
        "Line = as recorded.",
    ),
    "prices": _t(
        "Recorded price",
        "The price this book quoted for the outcome at that time.",
        "Each point is shown as recorded; nothing is smoothed or averaged.",
        "Price = as recorded, converted to the other odds formats. " + _AMERICAN,
    ),
}

_VALUE = {
    "book_key": _t(
        "Book with the best price",
        "The sportsbook whose price is compared with the consensus.",
        "It is the book with the best open, non-stale price for this outcome on this line.",
        "Book = the first qualifying book whose price equals the best price. " + _FRESH,
    ),
    "outcome_key": _t("Outcome", "The outcome this row is for.", _LABEL, "Outcome = as given."),
    "line": _t(
        "Line",
        "The line every compared price is quoted on.",
        "A moneyline has no line.",
        "Line = the line of the compared quotes, as given.",
    ),
    "best_price": _t(
        "Best price",
        "The best open, non-stale price for this outcome on this line.",
        "It is compared with the prices of at least two other books.",
        "Best price = the maximum of the qualifying books' prices. " + _FRESH,
    ),
    "consensus_probability": _t(
        "Consensus no-vig probability",
        "The average no-vig probability of this outcome at the other books on the same line.",
        "The book with the best price is left out, so it is not compared with itself.",
        "For each other book: implied probability / sum of its implied probabilities. "
        "Consensus = mean over those books. " + _AMERICAN,
    ),
    "books_in_consensus": _t(
        "Books in the consensus",
        "How many other books went into the consensus probability.",
        "A row needs at least two of them.",
        "Books = the number of other qualifying books on the same line. " + _FRESH,
    ),
    "edge": _t(
        "Edge",
        "The expected profit per unit staked at the best price if the consensus probability were "
        "right.",
        "It compares prices between books. It is not a prediction of the result.",
        "Edge = consensus probability x decimal price - 1.",
    ),
    "breakeven_probability": _t(
        "Break-even probability",
        "The probability at which the best price neither wins nor loses money on average.",
        "Compare it with the consensus probability.",
        "Break-even probability = 1 / decimal price.",
    ),
    "stale_after_seconds": _t(
        "Stale limit",
        "How old a quote may be, in seconds, before it is left out.",
        "It is a fixed setting that depends on the game's status.",
        "Stale limit = the configured number of seconds for the game's status.",
    ),
}

# ------------------------------------------------------ consensus stress (F09)
_WITHOUT = "The best book, consensus and edge are worked out again as if that book had no quote."
_CONSENSUS_STRESS = {
    "best_book_key": _t(
        "Book with the best price",
        "The sportsbook whose price the row compares with the consensus.",
        "It is the same book as the row's own best price.",
        "Book = the first qualifying book whose price equals the best price. " + _FRESH,
    ),
    "as_of": _t(
        "Time of the stress test",
        "The time the quotes' ages are measured at.",
        "It is the time the row was worked out.",
        "As of = the time of the calculation.",
    ),
    "book_keys": _t(
        "Sportsbook",
        "A book in this row's comparison, the book with the best price included.",
        _LABEL,
        "Book = as given, in the order of the quotes. " + _FRESH,
    ),
    "roles": _t(
        "Role",
        "Whether this book has the best price or is one of the consensus books.",
        "The book with the best price is never part of its own consensus.",
        "Role = best for the book with the best price, consensus for every other book.",
    ),
    "last_updated": _t(
        "Quote time",
        "When this book last updated its quote.",
        "It is the time the data gives for the quote.",
        "Quote time = as given.",
    ),
    "age_seconds": _t(
        "Quote age",
        "How old this book's quote was, in whole seconds, when the row was worked out.",
        "A quote a little ahead of the clock counts as no age at all.",
        "Age = time of the calculation - quote time, rounded down to whole seconds, at least 0.",
    ),
    "no_vig_probabilities": _t(
        "This book's no-vig probability",
        "This book's own probability for the outcome once its margin is taken out.",
        "The consensus is the mean of these over the consensus books.",
        "No-vig probability = implied probability / sum of the book's implied probabilities. "
        + _AMERICAN,
    ),
    "best_without_keys": _t(
        "Best book without it",
        "The book with the best price if this book had no quote.",
        "Removing a consensus book leaves the best book as it is.",
        "Best book without = the best book of the comparison without this book. " + _FRESH,
    ),
    "consensus_without": _t(
        "Consensus without it",
        "The consensus no-vig probability if this book had no quote.",
        "Empty when too few other books would be left for a comparison.",
        "Consensus without = mean no-vig probability of the other books, this book left out.",
    ),
    "edge_without": _t(
        "Edge without it",
        "The edge of the best price without this book, against the consensus without it.",
        "Empty when too few other books would be left for a comparison.",
        "Edge without = consensus without x decimal price of the best book without - 1.",
    ),
    "erases": _t(
        "Removal erases the edge",
        "Whether the row would no longer be listed if this book had no quote.",
        _WITHOUT,
        "Erases = no comparison is left, or the edge without it is not above the listing edge.",
    ),
    "coverage_min_books": _t(
        "Books needed for full coverage",
        "The fewest consensus books for which coverage is not called thin.",
        "It is a fixed setting of the method, the same for every row.",
        "Coverage minimum = the documented constant of the method.",
    ),
    "thin_coverage": _t(
        "Thin coverage",
        "Whether fewer consensus books than the coverage minimum feed the consensus.",
        "Few books make the consensus lean on each of them.",
        "Thin = books in the consensus < coverage minimum.",
    ),
    "one_book_erases": _t(
        "One book erases the edge",
        "Whether removing any one book would leave the row unlisted.",
        "It checks against the listing edge, not against your minimum-edge filter.",
        "One book erases = any book's removal erases the edge.",
    ),
    "fragile": _t(
        "Fragile",
        "Whether the comparison leans on a single book or on too few books.",
        "It describes the comparison. It is not a prediction of the result.",
        "Fragile = thin coverage or one book erases.",
    ),
}

# ------------------------------------------------------- trend stress (F10)
_TREND_GRADED = "Graded on the hit rate's line; games exactly on the line are not counted."
_TREND_MATERIAL = (
    "Material = no recent game is left, or the recent rate moves by at least the material "
    "change, or it no longer sits on the same side of the baseline rate."
)
_TREND_OT = "Empty when a game of the baseline has no overtime marker: the check is not made."


def _trend_sample(which: str, games: str, without_ot: bool) -> dict[str, Text]:
    """The count, sample and rate texts of one sample (recent or baseline), with or without
    games past regulation."""
    prefix = "ot_" if without_ot else ""
    name = which.capitalize() + (" without overtime" if without_ot else "")
    left_out = "Games past regulation are left out. " if without_ot else ""
    second = _TREND_OT if without_ot else _TREND_GRADED
    rule = " without the games past regulation" if without_ot else ""
    return {
        f"{prefix}{which}_over_count": _t(
            f"{name}: games over",
            f"How many of {games} finished above the line.",
            second,
            f"Over = the number of {games}{rule} with value > line.",
        ),
        f"{prefix}{which}_sample_size": _t(
            f"{name}: games counted",
            f"How many of {games} count toward this rate.",
            second,
            f"Sample = over + under of {games}{rule}.",
        ),
        f"{prefix}{which}_rate": _t(
            f"{name}: hit rate",
            f"The share of {games} that finished over the line. {left_out}".strip(),
            "It describes past games. It is not the chance that the next game goes over.",
            "Rate = over / sample, worked out exactly, rounded to 4 places.",
        ),
    }


_TREND_STRESS = {
    "as_of": _t(
        "Time of the stress test",
        "The time the trend stress test was worked out.",
        "It is the time of the answer it belongs to.",
        "As of = the time of the calculation.",
    ),
    "line": _t(
        "Line used for the stress test",
        "The line each past game is compared with.",
        "It is always the line of the hit rate beside it.",
        "Line = consensus line; else floor(median of the season's values) + 0.5.",
    ),
    **_trend_sample("recent", "the games in the window", False),
    **_trend_sample("baseline", "every logged game in the split", False),
    "baseline_ci_low": _t(
        "Baseline range, low end",
        "The low end of the 95% Wilson interval around the baseline hit rate.",
        "A small sample gives a wide range. It is not a forecast.",
        "Wilson interval with z = 1.96 on baseline over out of baseline sample, 4 places.",
    ),
    "baseline_ci_high": _t(
        "Baseline range, high end",
        "The high end of the 95% Wilson interval around the baseline hit rate.",
        "A small sample gives a wide range. It is not a forecast.",
        "Wilson interval with z = 1.96 on baseline over out of baseline sample, 4 places.",
    ),
    "shared_games": _t(
        "Games in both",
        "How many counted games are in both the window and the baseline.",
        "The recent games are part of the baseline, so the two rates are not independent.",
        "Shared = the number of counted games of the window that are also in the baseline.",
    ),
    "same_games": _t(
        "Same games",
        "Whether the window and the baseline hold exactly the same games.",
        "Then the two rates are one sample and compare nothing.",
        "Same = the games of the window equal the games of the baseline, in order.",
    ),
    "material_change": _t(
        "Material change",
        "How far the recent rate must move for a change to count as material.",
        "It is a fixed setting of the method, the same for every player.",
        "Material change = the documented constant of the method (TREND_MATERIAL_CHANGE).",
    ),
    "loo_flag": _t(
        "One game changes the result",
        "Whether dropping any one counted game of the baseline changes the result materially.",
        "A dropped game leaves every sample it is in. Empty when no recent game is counted.",
        "Flag = any single dropped game is material. " + _TREND_MATERIAL,
    ),
    "loo_rate_low": _t(
        "Recent rate with one game dropped, low end",
        "The lowest recent hit rate when one recent game is dropped.",
        "Empty with one recent game or none. It is not the chance of the next game.",
        "Low = min over the recent hits and misses of the recent rate with it dropped.",
    ),
    "loo_rate_high": _t(
        "Recent rate with one game dropped, high end",
        "The highest recent hit rate when one recent game is dropped.",
        "Empty with one recent game or none. It is not the chance of the next game.",
        "High = max over the recent hits and misses of the recent rate with it dropped.",
    ),
    "loo_baseline_rate_low": _t(
        "Baseline rate with one game dropped, low end",
        "The lowest baseline hit rate when any one counted game of the baseline is dropped.",
        "Empty with one baseline game or none. It is not the chance of the next game.",
        "Low = min over every dropped game of the baseline rate with it dropped.",
    ),
    "loo_baseline_rate_high": _t(
        "Baseline rate with one game dropped, high end",
        "The highest baseline hit rate when any one counted game of the baseline is dropped.",
        "Empty with one baseline game or none. It is not the chance of the next game.",
        "High = max over every dropped game of the baseline rate with it dropped.",
    ),
    "ot_reported": _t(
        "Overtime reported",
        "Whether every game of the baseline says if it went past regulation.",
        "A game without that marker is never read as a game without overtime.",
        "Reported = no game of the baseline lacks its overtime marker.",
    ),
    "ot_unknown_games": _t(
        "Games without an overtime marker",
        "How many games of the baseline do not say whether they went past regulation.",
        "While any is left, the overtime check is not made.",
        "Unknown = the number of baseline games whose overtime marker is not reported.",
    ),
    "ot_recent_games": _t(
        "Recent games past regulation",
        "How many games in the window went past regulation.",
        _TREND_OT,
        "Recent past regulation = the number of window games marked as overtime.",
    ),
    "ot_baseline_games": _t(
        "Baseline games past regulation",
        "How many logged games in the split went past regulation.",
        _TREND_OT,
        "Baseline past regulation = the number of baseline games marked as overtime.",
    ),
    **_trend_sample("recent", "the games in the window", True),
    **_trend_sample("baseline", "every logged game in the split", True),
    "ot_flag": _t(
        "Overtime changes the result",
        "Whether leaving out the games past regulation changes the result materially.",
        _TREND_OT,
        "Flag = the rates without overtime games are material. " + _TREND_MATERIAL,
    ),
    "verdict": _t(
        "Verdict",
        "One word for the stress test, from its two flags only.",
        "It describes how much the past rate leans on a few games, not the next game.",
        "Verdict = no_games, fragile_both, fragile_loo, fragile_ot, holds_ot_unknown or holds, "
        "first that applies.",
    ),
}

# --------------------------------------------------------------------- props
_OFFER_ROWS = {
    "book_keys": _t("Sportsbook", "The sportsbook this offer is from.", _LABEL, "Book = as given."),
    "stale": _t(
        "Stale",
        "Whether this offer is older than the stale limit for the game's status.",
        "A stale offer is shown but never counts as a best price or in the consensus line.",
        "Stale = time of the calculation - offer's update time > stale limit.",
    ),
    "best_over_marks": _t(
        "Best over mark",
        "Whether this over price is the highest among open, non-stale offers on the consensus "
        "line.",
        "Several books can share the mark.",
        "Best over = this over price equals the maximum of the qualifying over prices.",
    ),
    "best_under_marks": _t(
        "Best under mark",
        "Whether this under price is the highest among open, non-stale offers on the consensus "
        "line.",
        "Several books can share the mark.",
        "Best under = this under price equals the maximum of the qualifying under prices.",
    ),
    "lines": _t(
        "Line",
        "The stat line this book offers.",
        "It is shown as the book gives it.",
        "Line = as given.",
    ),
    "over": _t(
        "Over price",
        "This book's price for the player finishing over the line.",
        "It is shown as given and converted to the other odds formats.",
        "Price = as given. " + _AMERICAN,
    ),
    "under": _t(
        "Under price",
        "This book's price for the player finishing under the line.",
        "It is shown as given and converted to the other odds formats.",
        "Price = as given. " + _AMERICAN,
    ),
}

_PROP_CONSENSUS = {
    "line": _t(
        "Consensus line",
        "The stat line offered by the most open, non-stale books.",
        "A tie goes to the line nearest the median, then the lower one.",
        "Consensus line = the most common line among the qualifying offers. " + _FRESH,
    )
}

_PROP_BEST = {
    **{
        side: _t(
            f"Best {side} price",
            f"The highest {side} price among open, non-stale offers on the consensus line.",
            "On a tie the first book in the provider's order is shown.",
            f"Best {side} = the maximum of the qualifying {side} prices. " + _FRESH,
        )
        for side in ("over", "under")
    },
    **{
        f"{side}_book": _t(
            f"Book with the best {side} price",
            f"The sportsbook that offers the best {side} price.",
            "On a tie it is the first of the tied books in the provider's order.",
            f"Book = the first qualifying book whose {side} price equals the best price.",
        )
        for side in ("over", "under")
    },
}

_GAME_LOG = {
    "event_ids": _t("Game", "The game this value is from.", _LABEL, "Game = as given."),
    "values": _t(
        "Stat value",
        "The player's stat in this game, as the data provider reports it.",
        "Only games in the chosen window and split are listed, most recent first.",
        "Value = as reported; the list is cut to the window after the split is applied.",
    ),
}

_GRADING = {
    "line": _t(
        "Line used for the hit rate",
        "The line each past game is compared with.",
        "It is the consensus line, or without one the season median rounded down plus 0.5.",
        "Line = consensus line; else floor(median of the season's values) + 0.5.",
    )
}

_HIT_RATE = {
    "over_count": _t(
        "Games over",
        "How many of the selected games finished above the line.",
        "It counts past games only.",
        "Over = the number of selected games with value > line.",
    ),
    "under_count": _t(
        "Games under",
        "How many of the selected games finished below the line.",
        "It counts past games only.",
        "Under = the number of selected games with value < line.",
    ),
    "pushes": _t(
        "Games on the line",
        "How many of the selected games finished exactly on the line.",
        "They are left out of the hit rate.",
        "Pushes = the number of selected games with value = line.",
    ),
    "sample_size": _t(
        "Games counted",
        "How many selected games count toward the hit rate.",
        "Games exactly on the line are not counted.",
        "Sample = over + under.",
    ),
    "rate": _t(
        "Hit rate",
        "The share of the counted past games that finished over the line.",
        "It describes past games. It is not the chance that the next game goes over.",
        "Hit rate = over / (over + under), rounded to 4 places.",
    ),
    "ci_low": _t(
        "Hit rate range, low end",
        "The low end of the 95% Wilson interval around the past hit rate.",
        "A small sample gives a wide range. It is not a forecast.",
        "Wilson interval with z = 1.96 on over out of sample, rounded to 4 places.",
    ),
    "ci_high": _t(
        "Hit rate range, high end",
        "The high end of the 95% Wilson interval around the past hit rate.",
        "A small sample gives a wide range. It is not a forecast.",
        "Wilson interval with z = 1.96 on over out of sample, rounded to 4 places.",
    ),
}

_AVERAGES = {
    "window": _t(
        "Average over the window",
        "The player's mean stat over the selected games.",
        "Past games only.",
        "Mean = sum of the selected values / their number, rounded to 2 places.",
    ),
    "season": _t(
        "Season average",
        "The player's mean stat over every game of the season in the data.",
        "Past games only.",
        "Mean = sum of the season's values / their number, rounded to 2 places.",
    ),
    "home": _t(
        "Home average",
        "The player's mean stat in home games.",
        "Past games only.",
        "Mean = sum of the home values / their number, rounded to 2 places.",
    ),
    "away": _t(
        "Away average",
        "The player's mean stat in away games.",
        "Past games only.",
        "Mean = sum of the away values / their number, rounded to 2 places.",
    ),
    "vs_opponent": _t(
        "Average against the next opponent",
        "The player's mean stat in games against the next opponent.",
        "Past games only; often a small sample.",
        "Mean = sum of those values / their number, rounded to 2 places.",
    ),
}

_BOARD_HIT_RATE = {
    "rate": _t(
        "Last 10 hit rate",
        "The share of the player's last 10 listed games that finished over the consensus line.",
        "It describes past games. It is not the chance that the next game goes over.",
        "Hit rate = over / (over + under) over the last 10 values, rounded to 4 places.",
    ),
    "over_count": _t(
        "Last 10 games over",
        "How many of the last 10 listed games finished above the consensus line.",
        "Past games only.",
        "Over = the number of the last 10 values > consensus line.",
    ),
    "sample_size": _t(
        "Last 10 games counted",
        "How many of the last 10 listed games count toward the hit rate.",
        "Games exactly on the line are not counted.",
        "Sample = over + under over the last 10 values.",
    ),
}

# ------------------------------------------------------------------- tracker
_ENTERED = {
    "stake": _t(
        "Stake",
        "The amount staked, as you or the import entered it.",
        "Nothing is calculated.",
        "Stake = as entered.",
    ),
    "leg_positions": _t(
        "Leg position",
        "Where this leg sits in the bet.",
        "Shown as stored.",
        "Position = as stored.",
    ),
    "leg_lines": _t(
        "Leg line",
        "The line of this leg, as entered.",
        "Nothing is calculated.",
        "Line = as entered.",
    ),
    "leg_prices": _t(
        "Leg price",
        "The price of this leg, as entered, in every odds format.",
        "It is converted to the other formats; nothing else is calculated.",
        "Price = as entered, converted. " + _AMERICAN,
    ),
    "leg_closing_prices": _t(
        "Leg closing price",
        "The closing price of this leg, as entered, in every odds format.",
        "It is used for closing line value.",
        "Price = as entered, converted. " + _AMERICAN,
    ),
}

_PARLAY_PRICE = {
    "odds_decimal": _t(
        "Price from the legs",
        "The bet's price worked out from its legs when it was saved.",
        "It is the product of the leg prices.",
        "Price = leg 1 decimal x leg 2 decimal x ..., rounded half up to 6 places.",
    )
}

_SHOWN_PRICE = {
    "price": _t(
        "Bet price",
        "The bet's price in every odds format.",
        "It is the stored price, converted to the other formats.",
        "Price = the stored decimal price, converted. " + _AMERICAN,
    ),
    "decimal4": _t(
        "Decimal odds",
        "The bet's price as decimal odds.",
        "It is the stored price rounded to 4 places for display.",
        "Decimal odds = stored price, rounded to 4 places.",
    ),
}

_POTENTIAL = {
    "payout": _t(
        "Potential payout",
        "What the bet returns, stake included, if it wins at its price.",
        "It is 0 when the stake is not above 0.",
        "Payout = stake x decimal price, rounded half up to the cent.",
    ),
    "profit": _t(
        "Potential profit",
        "What the bet wins on top of the stake if it wins at its price.",
        "It is 0 when the stake is not above 0.",
        "Profit = stake x decimal price - stake, rounded half up to the cent.",
    ),
}

_UNSETTLED = {
    "payout": _t(
        "Payout",
        "No amount returned is recorded for this bet.",
        "It is pending, or it was imported settled without an amount.",
        "Payout = none until the bet is settled.",
    ),
    "profit": _t(
        "Profit",
        "No profit is recorded for this bet.",
        "It is pending, or it was imported settled without an amount.",
        "Profit = none until the bet is settled.",
    ),
}

_RESULT = _t(
    "Result",
    "The settled result of the bet.",
    "It is stored with the payout.",
    "Result = as settled.",
)

_SETTLE_SINGLE = {
    "result": _RESULT,
    "payout": _t(
        "Payout",
        "What the bet returned, stake included, for its result at its own price.",
        "A half result pays half the stake at the price; a cash-out returns its amount.",
        "Won: stake x price. Push or void: stake. Lost: 0. Rounded half up to the cent.",
    ),
    "profit": _t(
        "Profit",
        "What the bet won or lost: the payout less the stake.",
        "It is negative for a losing bet.",
        "Profit = payout - stake, rounded half up to the cent.",
    ),
}

_SETTLE_PARLAY = {
    "result": _t(
        "Result",
        "The parlay's result, worked out from each leg's result.",
        "Pushed and void legs drop out; one lost leg loses the parlay.",
        "Result = lost if any leg lost; else won, push or void from the counted legs.",
    ),
    "payout": _t(
        "Payout",
        "What the parlay returned, stake included.",
        "Pushed and void legs drop out of the price.",
        "Payout = stake x the unrounded product of the counted legs' prices, rounded half up to "
        "the cent.",
    ),
    "profit": _t(
        "Profit",
        "What the parlay won or lost: the payout less the stake.",
        "It is negative for a losing parlay.",
        "Profit = payout - stake, rounded half up to the cent.",
    ),
}

_IMPORTED = {
    "result": _t(
        "Result", "The result the import reported.", "Shown as given.", "Result = as imported."
    ),
    "payout": _t(
        "Payout",
        "The amount returned that the import reported.",
        "It is rounded to the cent.",
        "Payout = imported amount, rounded half up to the cent.",
    ),
    "profit": _t(
        "Profit",
        "The imported amount returned less the stake.",
        "It is negative for a losing bet.",
        "Profit = payout - stake, rounded half up to the cent.",
    ),
}

_SHOWN_MONEY = {
    "payout": _t(
        "Payout",
        "The stored amount returned, stake included.",
        "It is the amount saved when the bet was settled.",
        "Payout = the stored amount.",
    ),
    "profit": _t(
        "Profit",
        "The stored profit or loss of the bet.",
        "It is the amount saved when the bet was settled.",
        "Profit = the stored amount.",
    ),
}

_BET_CLV = {
    "clv": _t(
        "Closing line value",
        "How much better or worse your price was than the closing price.",
        "Shown only when every leg has a closing price. Above 0 means you beat the close.",
        "CLV = (product of leg prices) / (product of closing prices) - 1, rounded to 6 places.",
    )
}

_LEG_CLV = {
    "clvs": _t(
        "Leg closing line value",
        "How much better or worse this leg's price was than its closing price.",
        "Shown only when the leg has a closing price.",
        "CLV = leg price / closing price - 1, rounded to 6 places.",
    )
}

_VOID_NOTE = "Void bets are not counted as staked."


def _breakdown(prefix: str, what: str) -> dict[str, Text]:
    return {
        f"{prefix}[*].key": _t(
            what.capitalize(),
            f"The {what} of this row.",
            _LABEL,
            f"{what.capitalize()} = as entered.",
        ),
        f"{prefix}[*].bets": _t(
            "Bets",
            f"How many settled bets have this {what}.",
            "Pending bets are not counted.",
            "Bets = the number of settled bets in the group.",
        ),
        f"{prefix}[*].staked": _t(
            "Staked",
            f"The total staked on settled bets with this {what}.",
            _VOID_NOTE,
            "Staked = sum of stakes of the group's settled bets that are not void.",
        ),
        f"{prefix}[*].profit": _t(
            "Profit",
            f"The total profit or loss of settled bets with this {what}.",
            "It is negative when the group lost money.",
            "Profit = sum of the group's stored profits.",
        ),
        f"{prefix}[*].roi": _t(
            "Return on stake",
            f"Profit as a share of the amount staked on bets with this {what}.",
            _VOID_NOTE,
            "Return on stake = profit / staked, rounded to 6 places.",
        ),
    }


_SUMMARY = {
    "totals.staked": _t(
        "Total staked",
        "The total staked on your settled bets.",
        _VOID_NOTE,
        "Staked = sum of the stakes of settled bets that are not void.",
    ),
    "totals.profit": _t(
        "Total profit",
        "The total profit or loss of your settled bets.",
        "It is negative when you lost money overall.",
        "Profit = sum of the stored profits of settled bets.",
    ),
    "totals.roi": _t(
        "Return on stake",
        "Your total profit as a share of the total staked.",
        _VOID_NOTE,
        "Return on stake = total profit / total staked over settled bets, rounded to 6 places.",
    ),
    "totals.wins": _t(
        "Wins",
        "How many settled bets made a profit.",
        "Half wins and cash-outs above the stake count as wins.",
        "Wins = the number of settled bets with profit > 0.",
    ),
    "totals.losses": _t(
        "Losses",
        "How many settled bets lost money.",
        "Half losses and cash-outs below the stake count as losses.",
        "Losses = the number of settled bets with profit < 0.",
    ),
    "totals.pushes": _t(
        "Pushes",
        "How many settled bets neither won nor lost.",
        "Void bets count here too.",
        "Pushes = the number of settled bets with profit = 0.",
    ),
    "totals.pending_count": _t(
        "Pending bets",
        "How many bets are not settled yet.",
        "They are not in the totals.",
        "Pending = the number of pending bets.",
    ),
    "totals.pending_exposure": _t(
        "Pending stakes",
        "The total staked on bets that are not settled yet.",
        "It is what is at stake right now.",
        "Pending stakes = sum of the stakes of pending bets.",
    ),
    "totals.avg_clv": _t(
        "Average closing line value",
        "The mean closing line value of every bet that has one.",
        "Above 0 means your prices beat the close on average. It does not predict results.",
        "Average CLV = sum of the bets' CLV / their number, rounded to 6 places.",
    ),
    "totals.clv_sample": _t(
        "Bets with a closing line value",
        "How many bets have a closing price on every leg.",
        "Only these count toward the average.",
        "Sample = the number of bets with a CLV.",
    ),
    "totals.settled_count": _t(
        "Settled bets",
        "How many of your bets are settled.",
        "The totals are worked out over these.",
        "Settled = the number of settled bets.",
    ),
    **_breakdown("by_sport", "sport"),
    **_breakdown("by_market", "market"),
    **_breakdown("by_sportsbook", "sportsbook"),
    **_breakdown("by_bet_type", "bet type"),
    "timeline[*].date": _t(
        "Settlement date",
        "The UTC date of this point on the profit line.",
        "Dates with no settled bet are left out.",
        "Date = settlement date in UTC.",
    ),
    "timeline[*].cumulative_profit": _t(
        "Profit to date",
        "Your total profit from your first settled bet up to the end of this date.",
        "It is a running total of stored profits.",
        "Profit to date = sum of the profits of bets settled on or before this UTC date.",
    ),
}


def _groups(prefix: str, what: str) -> dict[str, Text]:
    base = _breakdown(prefix, what)
    return {
        **base,
        f"{prefix}[*].label": _t(
            what.capitalize(),
            f"The name of this {what}.",
            "A fixed label.",
            "Label = fixed text for the group.",
        ),
        f"{prefix}[*].win_rate": _t(
            "Win rate",
            f"The share of decided settled bets in this {what} that made a profit.",
            "Pushes and void bets are left out. It describes past bets only.",
            "Win rate = wins / (wins + losses), rounded to 6 places.",
        ),
    }


_ANALYTICS = {
    "settled_count": _SUMMARY["totals.settled_count"],
    **_groups("by_odds_band", "odds band"),
    **_groups("by_weekday", "weekday placed"),
    **_groups("by_month", "month settled"),
    "longest_win_streak": _t(
        "Longest winning run",
        "The most settled bets in a row that made a profit.",
        "Bets are taken in the order they were settled; pushes and void bets neither extend nor "
        "end a run.",
        "Longest run of consecutive bets with profit > 0, skipping bets with profit = 0.",
    ),
    "longest_loss_streak": _t(
        "Longest losing run",
        "The most settled bets in a row that lost money.",
        "Bets are taken in the order they were settled; pushes and void bets neither extend nor "
        "end a run.",
        "Longest run of consecutive bets with profit < 0, skipping bets with profit = 0.",
    ),
    "current_streak.kind": _t(
        "Current run",
        "Whether your latest settled bets are a winning or a losing run.",
        "It describes past bets only.",
        "Kind = win or loss from the latest bet with profit other than 0; none before any.",
    ),
    "current_streak.length": _t(
        "Current run length",
        "How many of your latest settled bets in a row share the same result.",
        "It describes past bets only and says nothing about the next one.",
        "Length = the number of latest bets in a row with the same sign of profit, skipping bets "
        "with profit = 0.",
    ),
    "average_stake": _t(
        "Average stake",
        "The mean stake of your settled bets.",
        _VOID_NOTE,
        "Average stake = sum of stakes / number of bets, rounded to the cent.",
    ),
    "average_odds": _t(
        "Average odds",
        "The mean decimal price of your settled bets, in every odds format.",
        _VOID_NOTE,
        "Average odds = sum of decimal prices / number of bets, converted. " + _AMERICAN,
    ),
    "clv.sample": _SUMMARY["totals.clv_sample"],
    "clv.average": _SUMMARY["totals.avg_clv"],
    "clv.share_beating_close": _t(
        "Share beating the close",
        "The share of bets with a closing line value whose price beat the closing price.",
        "It describes past bets only.",
        "Share = bets with CLV > 0 / bets with a CLV, rounded to 6 places.",
    ),
    "clv.buckets[*].key": _t(
        "Range",
        "The range of closing line value of this bar.",
        "A fixed range.",
        "Range = fixed bounds.",
    ),
    "clv.buckets[*].label": _t(
        "Range", "The name of this range.", "A fixed label.", "Label = fixed text."
    ),
    "clv.buckets[*].count": _t(
        "Bets in the range",
        "How many bets have a closing line value in this range.",
        "Each bet is counted once.",
        "Count = the number of bets whose CLV falls in the range.",
    ),
    "stake_distribution[*].key": _t(
        "Stake range", "The stake range of this bar.", "A fixed range.", "Range = fixed bounds."
    ),
    "stake_distribution[*].label": _t(
        "Stake range", "The name of this range.", "A fixed label.", "Label = fixed text."
    ),
    "stake_distribution[*].bets": _t(
        "Bets in the range",
        "How many settled bets have a stake in this range.",
        _VOID_NOTE,
        "Bets = the number of settled, not void bets whose stake falls in the range.",
    ),
    "stake_distribution[*].staked": _t(
        "Staked in the range",
        "The total staked on settled bets with a stake in this range.",
        _VOID_NOTE,
        "Staked = sum of those stakes.",
    ),
}

# --------------------------------------------------------------- calculators
_STEPS = _t(
    "Working",
    "The calculator's working, step by step, as text.",
    "Each step shows the numbers you entered and the result.",
    "Steps = text written by the calculator.",
)
_YOUR_PRICE = _t(
    "Price",
    "The price you entered, in every odds format.",
    "It is converted from the format you typed.",
    "Converted from the format entered. " + _AMERICAN,
)

_CONVERT = {"price": _YOUR_PRICE, "steps": _STEPS}

_NO_VIG = {
    "outcomes[*].label": _t(
        "Outcome", "The outcome's label, as entered or numbered.", "A label.", "Label = as entered."
    ),
    "outcomes[*].price": _YOUR_PRICE,
    "outcomes[*].implied_probability": _t(
        "Implied probability",
        "The probability the price implies, margin included.",
        "The implied probabilities of all outcomes add up to more than 1.",
        "Implied probability = 1 / decimal price, rounded to 6 places.",
    ),
    "outcomes[*].no_vig_probability": _t(
        "No-vig probability",
        "The implied probability with the book's margin removed.",
        "The no-vig probabilities of all outcomes add up to 1.",
        "No-vig = implied probability / sum of all implied probabilities, rounded to 6 places.",
    ),
    "outcomes[*].fair_price": _t(
        "Fair price",
        "The price that matches the no-vig probability, with no margin.",
        "It is shown in every odds format.",
        "Fair decimal price = 1 / no-vig probability.",
    ),
    "overround": _t(
        "Overround",
        "How much the implied probabilities add up to above 1.",
        "It is the book's margin on these prices.",
        "Overround = sum of implied probabilities - 1, rounded to 6 places.",
    ),
    "hold": _HOLD["holds"],
    "steps": _STEPS,
}

_EV = {
    "price": _YOUR_PRICE,
    "win_probability": _t(
        "Win probability",
        "The win probability you entered.",
        "Nothing is calculated.",
        "Win probability = as entered.",
    ),
    "stake": _t("Stake", "The stake you entered.", "Nothing is calculated.", "Stake = as entered."),
    "ev_per_unit": _t(
        "Expected value per unit",
        "The average profit per unit staked if your win probability is right.",
        "It is only as good as the probability you entered.",
        "EV per unit = p x (decimal price - 1) - (1 - p), rounded to 6 places.",
    ),
    "ev_percent": _t(
        "Expected value",
        "The expected value per unit as a percentage of the stake.",
        "It is only as good as the probability you entered.",
        "EV% = EV per unit x 100, rounded to 4 places.",
    ),
    "expected_profit": _t(
        "Expected profit",
        "The average profit on your stake if your win probability is right.",
        "It is an average over many bets, not the result of one.",
        "Expected profit = stake x EV per unit, rounded to the cent.",
    ),
    "breakeven_probability": _t(
        "Break-even probability",
        "The win probability at which this price neither wins nor loses on average.",
        "Compare it with the probability you entered.",
        "Break-even probability = 1 / decimal price, rounded to 6 places.",
    ),
    "edge": _t(
        "Difference from break-even",
        "Your win probability less the break-even probability.",
        "Above 0 means your probability is higher than the price implies.",
        "Difference = p - break-even probability, rounded to 6 places.",
    ),
    "steps": _STEPS,
}

_PARLAY = {
    "legs[*].label": _t(
        "Leg", "The leg's label, as entered or numbered.", "A label.", "Label = as entered."
    ),
    "legs[*].counted": _t(
        "Counted",
        "Whether this leg counts in the parlay's price.",
        "Pushed and void legs drop out.",
        "Counted = the leg is not push or void.",
    ),
    "legs[*].price": _YOUR_PRICE,
    "combined_price": _t(
        "Combined price",
        "The parlay's price, in every odds format.",
        "Pushed and void legs drop out.",
        "Combined decimal = product of the counted legs' decimal prices, converted.",
    ),
    "combined_decimal": _t(
        "Combined decimal odds",
        "The parlay's price as decimal odds.",
        "Pushed and void legs drop out.",
        "Combined decimal = product of the counted legs' decimal prices, rounded to 4 places.",
    ),
    "active_legs": _t(
        "Counted legs",
        "How many legs count in the price.",
        "Pushed and void legs are not counted.",
        "Counted legs = the number of legs not push or void.",
    ),
    "dropped_legs": _t(
        "Dropped legs",
        "How many legs dropped out.",
        "Pushed and void legs drop out.",
        "Dropped legs = the number of push or void legs.",
    ),
    "stake": _EV["stake"],
    "payout": _t(
        "Payout",
        "What the parlay returns, stake included, if every counted leg wins.",
        "Pushed and void legs drop out.",
        "Payout = stake x combined decimal, rounded to the cent.",
    ),
    "profit": _t(
        "Profit",
        "What the parlay wins on top of the stake if every counted leg wins.",
        "Pushed and void legs drop out.",
        "Profit = payout - stake, rounded to the cent.",
    ),
    "combined_probability": _t(
        "Combined probability",
        "The chance every counted leg wins, from the probabilities you entered.",
        "It assumes the legs are independent, so legs from one game give none.",
        "Combined probability = product of the counted legs' probabilities, rounded to 6 places.",
    ),
    "probability_status": _t(
        "Probability status",
        "Whether a combined probability could be given.",
        "It says why when none is given.",
        "Status = a fixed word.",
    ),
    "probability_note": _t(
        "Probability note",
        "Why the combined probability is or is not given.",
        "Fixed text.",
        "Note = fixed text.",
    ),
    "correlation_warnings": _t(
        "Warnings", "Legs that may depend on each other.", "Fixed text.", "Warnings = fixed text."
    ),
    "steps": _STEPS,
}

_CLV = {
    "price": _YOUR_PRICE,
    "closing_price": _t(
        "Closing price",
        "The closing price you entered, in every odds format.",
        "It is converted from the format you typed.",
        "Converted from the format entered. " + _AMERICAN,
    ),
    "clv": _BET_CLV["clv"],
    "clv_percent": _t(
        "Closing line value",
        "How much better or worse your price was than the closing price, as a percentage.",
        "Above 0 means you beat the close.",
        "CLV% = (price / closing price - 1) x 100, rounded to 4 places.",
    ),
    "beat_close": _t(
        "Beat the close",
        "Whether your price was better than the closing price.",
        "Yes when the CLV is above 0.",
        "Beat = CLV > 0.",
    ),
    "closing_no_vig_probability": _t(
        "No-vig closing probability",
        "The closing probability of your side with the margin removed.",
        "It needs the closing price of the other side.",
        "No-vig = implied probability / (sum of both sides' implied probabilities), rounded to 6 "
        "places.",
    ),
    "no_vig_probability_delta": _t(
        "Probability difference",
        "The no-vig closing probability less the implied probability of your price.",
        "Above 0 means the close rated your side higher than your price did.",
        "Difference = no-vig closing probability - 1 / your decimal price, rounded to 6 places.",
    ),
    "ev_at_close_percent": _t(
        "Expected value at the close",
        "Your price's expected value if the no-vig closing probability were right.",
        "It compares prices; it is not a result.",
        "EV% = (no-vig closing probability x decimal price - 1) x 100, rounded to 4 places.",
    ),
    "steps": _STEPS,
}

# ----------------------------------------------- F01 to F06 (written at integration)
# The methods the items merged before F07 registered (F01 Check My Bet, F03 placement
# prices and Leak Report, F05 records pack, F06 Dollar View). Their screens are not Tap to
# Explain screens; these texts are what ``POST /v1/explain`` shows for their records, and
# like every text here they await review (OQ-82).

_REASON = "A code that says why the figure is not given; it is empty when it is given."
_CHECK_FAIR = (
    "For each counted book: no-vig probability = implied probability / sum of the book's "
    "implied probabilities. Fair probability = mean over the books, rounded to 6 places."
)
_CHECK_COUNTED = (
    "Only open, non-stale books that price every outcome on the leg's exact line count, and "
    "at least 3 are needed."
)
_COST = "Cost per $100 = 100 x (1 - offered decimal price x fair probability), to the cent."

_CHECK_LEG = {
    "status": _t(
        "Check status",
        "Whether this leg could be given a fair price.",
        "When it cannot, the reason says why: too few books, a line not offered, or stale quotes.",
        "Status = priced when enough books quote the leg's exact line, else cannot price.",
    ),
    "reason": _t(
        "Why the leg is not priced",
        _REASON,
        "It is empty for a priced leg.",
        "Reason = the first rule the leg's quotes failed, as given.",
    ),
    "outcome_key": _t("Outcome", "The outcome this leg is for.", _LABEL, "Outcome = as read."),
    "line": _t(
        "Line",
        "The point spread or total of the leg as read from the slip.",
        "A moneyline has no line.",
        "Line = as read from the slip.",
    ),
    "offered": _t(
        "Offered price",
        "The price written on the slip for this leg, in every odds format.",
        "It is the slip's own price, converted to the other formats.",
        "Decimal = 1 + odds / 100 for plus odds and 1 + 100 / -odds for minus odds. " + _AMERICAN,
    ),
    "fair_probability": _t(
        "Fair probability",
        "The average probability of this outcome at the counted books, with each book's margin "
        "removed.",
        "It is a consensus estimate of the market's prices, not a prediction of the result.",
        _CHECK_FAIR,
    ),
    "fair_price": _t(
        "Fair price",
        "The price that matches the fair probability, in every odds format.",
        "A price above it pays more than the market's estimate; below it pays less.",
        "Fair decimal price = 1 / fair probability.",
    ),
    "books_used": _t(
        "Books in the fair price",
        "How many books' prices went into the fair probability.",
        _CHECK_COUNTED,
        "Books used = the number of qualifying books. " + _FRESH,
    ),
    "best_price": _t(
        "Best price",
        "The highest price for this outcome among the counted books.",
        "On a tie the first book in the provider's order is shown.",
        "Best price = the maximum of the counted books' prices. " + _FRESH,
    ),
    "best_book_key": _t(
        "Book with the best price",
        "The sportsbook that offers the best price for this outcome.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first counted book whose price equals the best price.",
    ),
    "best_line": _t(
        "Line of the best price",
        "The line the best price is quoted on: the leg's own line.",
        "A moneyline has no line.",
        "Line = as quoted.",
    ),
    "your_best_price": _t(
        "Best price at your books",
        "The highest price for this outcome among the counted books you hold an account with.",
        "It is empty when none of your books quotes the leg or your books are not known.",
        "Your best price = the maximum price of the counted books in your list.",
    ),
    "your_best_book_key": _t(
        "Your book with the best price",
        "Which of your sportsbooks offers your best price.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first of your counted books whose price equals your best price.",
    ),
    "your_best_line": _t(
        "Line of your best price",
        "The line your best price is quoted on: the leg's own line.",
        "A moneyline has no line.",
        "Line = as quoted.",
    ),
    "your_books_reason": _t(
        "Why there is no price at your books",
        _REASON,
        "Your books may not quote this leg, or you have not said which books you hold.",
        "Reason = none at your books, or books unknown, as given.",
    ),
    "cost_per_100": _t(
        "Cost per $100",
        "What the offered price gives up per $100 staked if the fair probability were right.",
        "Below zero, the offered price pays more than the market's estimate.",
        _COST,
    ),
    "cost_reason": _t(
        "Why there is no cost",
        _REASON,
        "The slip may give no price for this leg.",
        "Reason = no offered price, as given.",
    ),
    "stale_after_seconds": _t(
        "Stale limit",
        "How old a book's quote may be, in seconds, before it is left out.",
        "It is a fixed setting that depends on whether the game is upcoming or in progress.",
        "Stale limit = the configured number of seconds for the game's status.",
    ),
}

_CHECK_UNPRICED = {
    **_CHECK_LEG,
    "status": _t(
        "Check status",
        "This leg could not be matched to a market, so it has no fair price.",
        "Only the price and selection read from the slip are shown.",
        "Status = cannot price.",
    ),
    "reason": _t(
        "Why the leg is not priced",
        _REASON,
        "The reason for a leg that was not matched is given with the check, not by this record.",
        "Reason = none recorded.",
    ),
}

_CHECK_SLIP = {
    "status": _t(
        "Parlay check status",
        "Whether the parlay as a whole could be given a fair price.",
        "Two legs that may share a game, or a leg without a fair price, leave it unpriced.",
        "Status = priced when every leg is priced and the legs are in different games.",
    ),
    "reason": _t(
        "Why the parlay is not priced",
        _REASON,
        "It is empty for a priced parlay and for a single bet.",
        "Reason = the first rule the slip failed, as given.",
    ),
    "legs_counted": _t(
        "Legs counted",
        "How many legs were read from the slip.",
        "The slip is not priced when this differs from the number of legs it states.",
        "Legs counted = the number of legs read.",
    ),
    "fair_probability": _t(
        "Fair probability of the parlay",
        "The chance that every leg wins if each leg's fair probability were right and the legs "
        "were independent.",
        "It is built from consensus estimates of the market, not from a prediction.",
        "Fair probability = product of the legs' fair probabilities, rounded to 6 places.",
    ),
    "fair_price": _t(
        "Fair price of the parlay",
        "The parlay price that matches its fair probability, in every odds format.",
        "A parlay price above it pays more than the market's estimate.",
        "Fair decimal price = 1 / fair probability.",
    ),
    "min_books_used": _t(
        "Fewest books behind a leg",
        "The smallest number of books behind any one leg's fair probability.",
        "It is the parlay's weakest sample.",
        "Fewest books = the minimum of the legs' books used.",
    ),
    "as_of": _t(
        "Prices as of",
        "The time of the oldest prices used for any leg.",
        "A leg priced from the archive uses the time its quotes were captured.",
        "As of = the earliest of the legs' times.",
    ),
    "offered": _t(
        "Offered parlay price",
        "The parlay price the cost is worked out from, in every odds format.",
        "It is the slip's total when it gives one, otherwise the product of the legs' prices.",
        "Offered decimal = the slip's total, or the product of the legs' decimal prices.",
    ),
    "offered_source": _t(
        "Where the offered price comes from",
        "Whether the offered parlay price is the slip's total or the product of its legs.",
        _LABEL,
        "Source = as decided when the slip was read.",
    ),
    "cost_per_100": _t(
        "Cost per $100",
        "What the offered parlay price gives up per $100 staked if the fair probability were "
        "right.",
        "Below zero, the offered price pays more than the market's estimate.",
        _COST,
    ),
    "cost_reason": _t(
        "Why there is no cost",
        _REASON,
        "The slip may give no usable price, or a price that is not clear.",
        "Reason = the first rule the offered price failed, as given.",
    ),
}

_AT_PLACEMENT = "The archive's quotes as of the moment you placed the bet are used."

_PLACEMENT = {
    "statuses": _t(
        "Priced at placement",
        "Whether this leg could be priced from the archive at the time the bet was placed.",
        "A leg not captured by the archive, or with only stale quotes, cannot be priced.",
        "Status = priced when an open, non-stale quote for the leg existed at placement.",
    ),
    "reasons": _t(
        "Why the leg is not priced",
        _REASON,
        _AT_PLACEMENT,
        "Reason = the archive's coverage reason or the first rule the quotes failed.",
    ),
    "your_books_reasons": _t(
        "Why there is no price at your books",
        _REASON,
        "Your books may not have quoted the leg, or you have not said which books you hold.",
        "Reason = none at your books, or books unknown, as given.",
    ),
    "lines": _t("Line", "The line of the leg as you recorded it.", _LABEL, "Line = as entered."),
    "your_prices": _t(
        "Your price",
        "The price you recorded for this leg, in every odds format.",
        "It is your own record, not a market price.",
        "Your price = the recorded decimal price, converted to the other formats.",
    ),
    "best_overall_prices": _t(
        "Best price at placement",
        "The highest open, non-stale price for the leg at any book when the bet was placed.",
        _AT_PLACEMENT,
        "Best price = the maximum of the qualifying archived prices. " + _FRESH,
    ),
    "best_overall_book_keys": _t(
        "Book with the best price at placement",
        "The sportsbook that offered the best price for the leg at placement.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first qualifying book whose price equals the best price.",
    ),
    "best_overall_lines": _t(
        "Line of the best price",
        "The line the best price at placement was quoted on.",
        "A moneyline has no line.",
        "Line = as archived.",
    ),
    "best_prices": _t(
        "Best price at your books at placement",
        "The highest open, non-stale price for the leg at your books when the bet was placed.",
        _AT_PLACEMENT,
        "Best price = the maximum of the qualifying archived prices at your books. " + _FRESH,
    ),
    "best_book_keys": _t(
        "Your book with the best price",
        "Which of your sportsbooks offered your best price at placement.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first of your qualifying books whose price equals the best price.",
    ),
    "best_lines": _t(
        "Line of your best price",
        "The line your best price at placement was quoted on.",
        "A moneyline has no line.",
        "Line = as archived.",
    ),
}

_INTERVAL = "Given from 10 bets as a 95% interval; with fewer, or with no variation, none is given."
_INTERVAL_FORMULA = "Interval = rate -/+ 1.96 x its delta-method standard error, within its range."
_STRAIGHT = "Only straight bets with one structured leg are compared with the archive."


def _bound(name: str, what: str, side: str) -> Text:
    return _t(
        f"{name}, {side} bound",
        f"The {side} end of the 95% interval around {what}.",
        _INTERVAL,
        _INTERVAL_FORMULA,
    )


def _interval_reason(what: str) -> Text:
    return _t(
        "Why there is no interval",
        f"Why no interval is given for {what}.",
        "Too few bets, or every bet at the same rate, leaves it out.",
        "Reason = too few bets or no variation, as given.",
    )


def _count(name: str, one: str, two: str, formula: str) -> Text:
    return _t(name, one, two, formula)


_LEAK_WEEK = {
    "status": _t(
        "Report status",
        "Whether the week's cost and CLV figures are given.",
        "Above the weekly bet limit only the results are given.",
        "Status = ok, or too many bets when the week holds more than the limit.",
    ),
    "bets_count": _count(
        "Bets in the week",
        "How many of your bets fall in this week.",
        "Every bet placed in the week counts, whatever its type.",
        "Bets = the number of your bets placed in the week.",
    ),
    "max_bets": _t(
        "Weekly bet limit",
        "The most bets a week's cost and CLV figures are worked out for.",
        "It is a fixed setting.",
        "Limit = the configured number of bets.",
    ),
    "min_interval_sample": _t(
        "Bets needed for an interval",
        "The fewest bets a rate's interval is given for.",
        "It is a fixed setting.",
        "Minimum = the configured number of bets.",
    ),
    "max_gap_seconds": _t(
        "Archive gap limit",
        "The largest gap, in seconds, between archive captures that still counts as covered.",
        "It is a fixed setting of the archive.",
        "Gap limit = the configured number of seconds.",
    ),
    "cost_priced": _count(
        "Bets compared",
        "How many bets could be compared with the best price at your books at placement.",
        _STRAIGHT,
        "Compared = the number of bets with a best price at your books at placement.",
    ),
    "cost_not_priced": _count(
        "Bets not compared",
        "How many bets could not be compared with the best price at your books.",
        "The reasons are listed with their counts.",
        "Not compared = bets in the week - bets compared.",
    ),
    "cost_at_or_better": _count(
        "Bets at or above the best price",
        "How many compared bets got a price at least as good as the best at your books.",
        "Prices are compared before any amount is rounded.",
        "Count = compared bets whose price >= the best price at your books.",
    ),
    "cost_overpaid": _t(
        "Paid above the best price",
        "The dollars your compared bets gave up against the best price at your books.",
        "A bet at or above the best price adds nothing.",
        "Per bet: stake x (1 - your price / best price), never below 0, to the cent. Total = sum.",
    ),
    "cost_staked": _t(
        "Staked on compared bets",
        "The total staked on the bets that were compared.",
        _STRAIGHT,
        "Staked = sum of the stakes of the compared bets.",
    ),
    "cost_share": _t(
        "Share of stake paid above the best price",
        "The dollars paid above the best price as a share of the amount staked on compared bets.",
        "It describes your prices, not your results.",
        "Share = paid above the best price / staked on compared bets, rounded to 6 places.",
    ),
    "cost_share_low": _bound("Share paid above the best price", "the share", "lower"),
    "cost_share_high": _bound("Share paid above the best price", "the share", "upper"),
    "cost_interval_reason": _interval_reason("the share paid above the best price"),
    "cost_reasons": _t(
        "Why bets were not compared",
        "Each reason a bet could not be compared with the best price.",
        "The most frequent reason is listed first.",
        "Reasons = the distinct reasons, most frequent first, then by name.",
    ),
    "cost_reason_counts": _count(
        "Bets per reason",
        "How many bets each reason applies to.",
        "The counts follow the order of the reasons.",
        "Count = the number of bets with that reason.",
    ),
    "results_settled": _count(
        "Settled bets",
        "How many of the week's bets are settled.",
        "Pending bets are counted separately.",
        "Settled = the number of settled bets in the week.",
    ),
    "results_pending": _count(
        "Pending bets",
        "How many of the week's bets are still open.",
        "They are not in the results until they settle.",
        "Pending = the number of open bets in the week.",
    ),
    "results_without_amount": _count(
        "Settled without an amount",
        "How many settled bets have no recorded profit.",
        "They are left out of the results.",
        "Count = settled bets with no stored profit.",
    ),
    "results_sample": _count(
        "Bets in the results",
        "How many bets the results are worked out from.",
        "Void bets and bets without a recorded profit are left out.",
        "Sample = settled bets that are not void and have a stored profit.",
    ),
    "results_staked": _t(
        "Staked",
        "The total staked on the bets in the results.",
        _VOID_NOTE,
        "Staked = sum of the stakes of the bets in the results.",
    ),
    "results_profit": _t(
        "Profit",
        "The total profit or loss of the bets in the results.",
        "It is negative when the week lost money.",
        "Profit = sum of the stored profits of the bets in the results.",
    ),
    "results_roi": _t(
        "Return on stake",
        "The week's profit as a share of the amount staked.",
        "It describes past results, not what will happen next.",
        "Return on stake = profit / staked, rounded to 6 places.",
    ),
    "results_roi_low": _bound("Return on stake", "the return on stake", "lower"),
    "results_roi_high": _bound("Return on stake", "the return on stake", "upper"),
    "results_interval_reason": _interval_reason("the return on stake"),
    "type_keys": _t("Bet type", "The bet type of this row.", _LABEL, "Bet type = as entered."),
    "type_bets": _count(
        "Bets",
        "How many of the week's bets have this bet type.",
        "Every bet of the type counts, settled or not.",
        "Bets = the number of the week's bets of this type.",
    ),
    "type_settled": _count(
        "Settled bets",
        "How many bets of this type are settled.",
        "Pending bets are not counted.",
        "Settled = the number of settled bets of this type.",
    ),
    "type_sample": _count(
        "Bets in the results",
        "How many bets of this type the results are worked out from.",
        "Void bets and bets without a recorded profit are left out.",
        "Sample = settled bets of this type that are not void and have a stored profit.",
    ),
    "type_staked": _t(
        "Staked",
        "The total staked on bets of this type in the results.",
        _VOID_NOTE,
        "Staked = sum of the stakes of this type's bets in the results.",
    ),
    "type_profit": _t(
        "Profit",
        "The total profit or loss of bets of this type in the results.",
        "It is negative when the type lost money.",
        "Profit = sum of the stored profits of this type's bets in the results.",
    ),
    "type_roi": _t(
        "Return on stake",
        "Profit as a share of the amount staked on bets of this type.",
        "It describes past results, not what will happen next.",
        "Return on stake = profit / staked, rounded to 6 places.",
    ),
    "type_roi_low": _bound("Return on stake", "this type's return on stake", "lower"),
    "type_roi_high": _bound("Return on stake", "this type's return on stake", "upper"),
    "type_interval_reasons": _interval_reason("this type's return on stake"),
    "clv_sample": _count(
        "Bets with a CLV",
        "How many bets could be compared with the best close at your books.",
        _STRAIGHT,
        "Sample = the number of bets with a CLV.",
    ),
    "clv_beat_close": _count(
        "Bets that beat the close",
        "How many of those bets got a better price than the best close at your books.",
        "Beating the close describes the price you took, not the result.",
        "Count = bets with a CLV above 0.",
    ),
    "clv_average": _t(
        "Average CLV",
        "The mean closing line value of the bets with a CLV.",
        "Above zero, your prices were on average better than the close at your books.",
        "Per bet: CLV = your price / best close at your books - 1. Average = mean, 6 places.",
    ),
    "clv_low": _bound("Average CLV", "the average CLV", "lower"),
    "clv_high": _bound("Average CLV", "the average CLV", "upper"),
    "clv_interval_reason": _interval_reason("the average CLV"),
    "clv_pending_close": _count(
        "Bets waiting for the close",
        "How many bets have no closing price yet because their game has not closed.",
        "They get a CLV once the close is captured.",
        "Count = bets whose close is not yet captured.",
    ),
    "clv_not_priced": _count(
        "Bets without a CLV",
        "How many bets could not be compared with the close for another reason.",
        "The reasons are listed with their counts.",
        "Count = bets with a reason other than waiting for the close.",
    ),
    "clv_reasons": _t(
        "Why bets have no CLV",
        "Each reason a bet could not be compared with the close.",
        "The most frequent reason is listed first.",
        "Reasons = the distinct reasons, most frequent first, then by name.",
    ),
    "clv_reason_counts": _count(
        "Bets per reason",
        "How many bets each reason applies to.",
        "The counts follow the order of the reasons.",
        "Count = the number of bets with that reason.",
    ),
    "bet_ids": _t(
        "Bet", "The bet this row is for.", "It is the bet's own identifier.", "Id = as stored."
    ),
    "bet_stakes": _t(
        "Stake",
        "The amount you staked on this bet.",
        "It is your own record.",
        "Stake = as entered.",
    ),
    "bet_your_prices": _t(
        "Your price",
        "The price you recorded for this bet, in every odds format.",
        "It is your own record, not a market price.",
        "Your price = the recorded decimal price, converted to the other formats.",
    ),
    "bet_best_prices": _t(
        "Best price at your books at placement",
        "The highest open, non-stale price at your books for this bet when it was placed.",
        _AT_PLACEMENT,
        "Best price = the maximum archived price at your books, at a bet's recorded precision.",
    ),
    "bet_best_book_keys": _t(
        "Your book with the best price",
        "Which of your sportsbooks offered the best price at placement.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first of your qualifying books whose price equals the best price.",
    ),
    "bet_best_overall_prices": _t(
        "Best price at any book at placement",
        "The highest open, non-stale price at any book for this bet when it was placed.",
        _AT_PLACEMENT,
        "Best price = the maximum of the qualifying archived prices. " + _FRESH,
    ),
    "bet_best_overall_book_keys": _t(
        "Book with the best price",
        "The sportsbook that offered the best price at any book at placement.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first qualifying book whose price equals the best price.",
    ),
    "bet_overpaid": _t(
        "Paid above the best price",
        "What this bet gave up against the best price at your books when it was placed.",
        "A bet at or above the best price paid nothing above it.",
        "Paid above = stake x (1 - your price / best price), never below 0, to the cent.",
    ),
    "bet_cost_reasons": _t(
        "Why the bet is not compared",
        _REASON,
        _STRAIGHT,
        "Reason = the archive's reason or the first rule the quotes failed, as given.",
    ),
    "bet_close_prices": _t(
        "Best close at your books",
        "The best price at your books at the last capture before the game started.",
        "It is the price your bet's CLV is measured against.",
        "Best close = the maximum archived price at your books at the last pregame capture.",
    ),
    "bet_close_book_keys": _t(
        "Your book with the best close",
        "Which of your sportsbooks offered the best closing price.",
        "On a tie it is the first of the tied books in the provider's order.",
        "Book = the first of your qualifying books whose price equals the best close.",
    ),
    "bet_clvs": _t(
        "CLV",
        "How much better or worse your price was than the best close at your books.",
        "It describes the price you took, not the result.",
        "CLV = your price / best close at your books - 1, rounded to 6 places.",
    ),
    "bet_clv_reasons": _t(
        "Why the bet has no CLV",
        _REASON,
        "Its game may not have closed yet, or the archive did not capture its close.",
        "Reason = the archive's reason or the first rule the quotes failed, as given.",
    ),
}

_IN_YEAR = (
    "A settled bet counts in the tax year of its settlement date in the chosen time zone, or "
    "its placement date when it has no settlement."
)
_WIN_LOSS = "A bet with a profit adds to winnings and one with a loss adds to losses."
_STATEMENT = "Amounts are read from the statements you imported, as written."
_CENTS = "Exact arithmetic in cents; nothing is rounded."


def _money(name: str, one: str, two: str, formula: str) -> Text:
    return _t(name, one, two, formula + " " + _CENTS)


def _book_figures(prefix: str, where: str) -> dict[str, Text]:
    """The tracker and statement figures of one sportsbook or one day."""
    return {
        f"{prefix}.sportsbook": _t(
            "Sportsbook", f"The sportsbook of this {where}.", _LABEL, "Sportsbook = as entered."
        ),
        f"{prefix}.wagers": _count(
            "Bets",
            f"How many of your settled bets with an amount fall on this {where}.",
            _IN_YEAR,
            "Bets = the number of counted bets.",
        ),
        f"{prefix}.winnings": _money(
            "Winnings",
            f"The total profit of your winning bets on this {where}.",
            _WIN_LOSS,
            "Winnings = sum of the profits above zero.",
        ),
        f"{prefix}.losses": _money(
            "Losses",
            f"The total lost on your losing bets on this {where}.",
            _WIN_LOSS,
            "Losses = sum of the losses, written as a positive amount.",
        ),
        f"{prefix}.net": _money(
            "Net",
            f"Winnings minus losses on this {where}.",
            "It is negative when you lost money.",
            "Net = winnings - losses.",
        ),
        f"{prefix}.statement_wagers": _count(
            "Statement bets",
            f"How many statement lines fall on the covered days of this {where}.",
            _STATEMENT,
            "Bets = the number of statement lines counted.",
        ),
        f"{prefix}.statement_winnings": _money(
            "Statement winnings",
            f"The winnings the statements show for the covered days of this {where}.",
            _STATEMENT,
            "Winnings = sum of the statement profits above zero.",
        ),
        f"{prefix}.statement_losses": _money(
            "Statement losses",
            f"The losses the statements show for the covered days of this {where}.",
            _STATEMENT,
            "Losses = sum of the statement losses, written as a positive amount.",
        ),
        f"{prefix}.statement_net": _money(
            "Statement net",
            f"Statement winnings minus statement losses for this {where}.",
            _STATEMENT,
            "Net = statement winnings - statement losses.",
        ),
        f"{prefix}.status": _t(
            "Comparison",
            f"How your tracker compares with the statements for this {where}.",
            "They match, match on net only, differ, or no statement covers it.",
            "Status = the result of comparing winnings, losses and net, as given.",
        ),
    }


_TAX_YEAR = {
    "tax_year": _t("Tax year", "The calendar year of the report.", _LABEL, "Tax year = as chosen."),
    "time_zone": _t(
        "Time zone",
        "The time zone that decides which day and year a bet falls in.",
        _LABEL,
        "Time zone = as chosen.",
    ),
    "through": _t(
        "Counted through",
        "The last day the report covers: the end of the year, or today if earlier.",
        "Days after it are not yet part of the year.",
        "Through = the earlier of the year's last day and today in the chosen time zone.",
    ),
    "totals.wagers": _count(
        "Bets counted",
        "How many of your settled bets with an amount fall in the tax year.",
        _IN_YEAR,
        "Bets = the number of counted bets.",
    ),
    "totals.winnings": _money(
        "Winnings",
        "The total profit of your winning bets in the tax year.",
        _WIN_LOSS,
        "Winnings = sum of the profits above zero.",
    ),
    "totals.losses": _money(
        "Losses",
        "The total lost on your losing bets in the tax year.",
        _WIN_LOSS,
        "Losses = sum of the losses, written as a positive amount.",
    ),
    "totals.net": _money(
        "Net",
        "Winnings minus losses for the tax year.",
        "It is negative when you lost money over the year.",
        "Net = winnings - losses.",
    ),
    "totals.dated_by_placement": _count(
        "Dated by placement",
        "How many counted bets have no settlement time and are dated by their placement.",
        "Their day can differ from the day the book settled them.",
        "Count = counted bets dated by placement.",
    ),
    "totals.wagers_without_amount": _count(
        "Bets without an amount",
        "How many settled bets in the year have no recorded profit.",
        "They are left out of every amount.",
        "Count = settled bets in the year with no stored profit.",
    ),
    **_book_figures("by_sportsbook[*]", "sportsbook"),
    "by_sportsbook[*].covered_days": _count(
        "Days covered by statements",
        "How many days of the year your imported statements cover for this sportsbook.",
        "Only covered days are compared with the tracker.",
        "Covered days = the number of the year's dates inside a statement's period.",
    ),
    "by_sportsbook[*].tracker_covered_winnings": _money(
        "Tracker winnings on covered days",
        "Your tracker's winnings on the days a statement covers.",
        "These are the figures compared with the statements.",
        "Winnings = sum of the tracker profits above zero on covered days.",
    ),
    "by_sportsbook[*].tracker_covered_losses": _money(
        "Tracker losses on covered days",
        "Your tracker's losses on the days a statement covers.",
        "These are the figures compared with the statements.",
        "Losses = sum of the tracker losses on covered days, as a positive amount.",
    ),
    "by_sportsbook[*].tracker_covered_net": _money(
        "Tracker net on covered days",
        "Your tracker's winnings minus losses on the days a statement covers.",
        "These are the figures compared with the statements.",
        "Net = tracker winnings - tracker losses on covered days.",
    ),
    "by_sportsbook[*].difference_winnings": _money(
        "Difference in winnings",
        "Statement winnings minus your tracker's winnings on the covered days.",
        "Zero means they agree to the cent.",
        "Difference = statement winnings - tracker winnings on covered days.",
    ),
    "by_sportsbook[*].difference_losses": _money(
        "Difference in losses",
        "Statement losses minus your tracker's losses on the covered days.",
        "Zero means they agree to the cent.",
        "Difference = statement losses - tracker losses on covered days.",
    ),
    "by_sportsbook[*].difference_net": _money(
        "Difference in net",
        "Statement net minus your tracker's net on the covered days.",
        "Zero means they agree to the cent.",
        "Difference = statement net - tracker net on covered days.",
    ),
    **_book_figures("days[*]", "day"),
    "days[*].date": _t(
        "Date", "The day of this row in the chosen time zone.", _LABEL, "Date = as counted."
    ),
    "days[*].covered": _t(
        "Covered by a statement",
        "Whether one of your imported statements covers this day for this sportsbook.",
        "Only covered days are compared.",
        "Covered = the day is inside a statement's period.",
    ),
    "missing_periods[*].sportsbook": _t(
        "Sportsbook", "The sportsbook with no statement for these days.", _LABEL, "As entered."
    ),
    "missing_periods[*].start": _t(
        "From", "The first day of a run of days no statement covers.", _LABEL, "Start = as found."
    ),
    "missing_periods[*].end": _t(
        "To", "The last day of a run of days no statement covers.", _LABEL, "End = as found."
    ),
    "missing_periods[*].days": _count(
        "Days",
        "How many days the uncovered run lasts.",
        "Runs are counted up to the last day the report covers.",
        "Days = end - start + 1.",
    ),
    "missing_periods[*].wagers": _count(
        "Bets in the run",
        "How many of your counted bets fall in this uncovered run.",
        "Their amounts are in your tracker but not checked against a statement.",
        "Bets = the number of counted bets dated inside the run.",
    ),
    "counted[*].line": _t(
        "Bet counted",
        "Which recorded bet line this entry counts.",
        "It points into the record's list of bets.",
        "Line = the position of the bet in the recorded list.",
    ),
    "counted[*].date": _t(
        "Date counted",
        "The day the bet is counted on in the chosen time zone.",
        _IN_YEAR,
        "Date = the settlement (or placement) time, in the chosen time zone.",
    ),
}

_LOSS_ESTIMATE = {
    "status": _t(
        "Estimate status",
        "Whether a federal loss rule is on file for this tax year.",
        "Without one, no estimate is given.",
        "Status = estimated when a rule covers the year, else no rule for the year.",
    ),
    "wagers": _TAX_YEAR["totals.wagers"],
    "wagers_without_amount": _TAX_YEAR["totals.wagers_without_amount"],
    "winnings": _TAX_YEAR["totals.winnings"],
    "losses": _TAX_YEAR["totals.losses"],
    "loss_fraction": _t(
        "Share of losses allowed",
        "The share of losses the federal rule on file allows for this tax year.",
        "It comes from the rule as recorded, with the date it was checked.",
        "Fraction = as recorded in the rule.",
    ),
    "loss_cap": _money(
        "Losses allowed by the rule",
        "The share of your losses the rule allows.",
        "It is rounded half up to the cent.",
        "Loss cap = share of losses allowed x losses.",
    ),
    "deductible_estimate": _money(
        "Estimated deductible losses",
        "The losses the rule would allow, never more than your winnings.",
        "It is an estimate from your own records, not tax advice.",
        "Estimate = the lesser of the loss cap and the winnings.",
    ),
    "limited_by": _t(
        "Limited by",
        "Whether the estimate is set by your winnings or by the rule's share of losses.",
        _LABEL,
        "Limited by = winnings when they are below the loss cap, else losses.",
    ),
    "checked_on": _t(
        "Rule checked on",
        "The day the rule on file was last checked.",
        _LABEL,
        "Date = as recorded in the rule.",
    ),
    "citation": _t(
        "Source of the rule",
        "Where the rule on file comes from.",
        _LABEL,
        "Citation = as recorded in the rule.",
    ),
}

_DOLLAR_FORMULA = (
    "Won = 100 x (d - 1); fair won = 100 x (1/p - 1); cost = 100 x (1 - p x d); exact, "
    "rounded once half up to the cent."
)


def _dollars(what: str, two: str) -> Text:
    return _t(
        "Dollars per $100",
        f"{what} restated as what $100 risked wins, what it would win at the fair price, and "
        "the expected cost.",
        two,
        _DOLLAR_FORMULA,
    )


_AGAINST_CONSENSUS = (
    "The fair price is the consensus estimate of the compared books; with fewer than 2 there "
    "is no cost."
)
_NOT_KEPT = "A tracked bet is not compared with a fair price, so no cost is given."

_DOLLARS_BEST_MONEYLINE = {
    side: _dollars(f"The best {side} moneyline price", _AGAINST_CONSENSUS)
    for side in ("home", "away", "draw")
}
_DOLLARS_BOOK_ROWS = {
    "rows": _dollars("Each book's price", _AGAINST_CONSENSUS),
    "consensus": _dollars(
        "The consensus fair price", "It is the fair price itself, so it has no cost."
    ),
    "best": _dollars("Each best price", _AGAINST_CONSENSUS),
}
_DOLLARS_VALUE_ROW = {"best_price": _dollars("The row's best price", _AGAINST_CONSENSUS)}
_DOLLARS_PROP_OFFERS = {
    "over": _dollars("Each book's over price", _AGAINST_CONSENSUS),
    "under": _dollars("Each book's under price", _AGAINST_CONSENSUS),
    "best_over": _dollars("The best over price", _AGAINST_CONSENSUS),
    "best_under": _dollars("The best under price", _AGAINST_CONSENSUS),
}
_DOLLARS_BET_PRICE = {"price": _dollars("Your bet's price", _NOT_KEPT)}
_DOLLARS_BET_LEGS = {
    "legs": _dollars("Each leg's price", _NOT_KEPT),
    "closing_legs": _dollars("Each leg's closing price", _NOT_KEPT),
}
_DOLLARS_CONVERT = {
    "price": _dollars("The price you typed", "There is no fair price to compare, so no cost.")
}
_DOLLARS_NO_VIG = {
    "prices": _dollars(
        "Each price you typed", "The fair price is the no-vig price of your prices."
    ),
    "fair_prices": _dollars(
        "Each fair price", "It is the fair price itself, built from your prices, so it has no cost."
    ),
}
_DOLLARS_EV = {
    "price": _dollars("The price you typed", "The fair price is the win probability you entered.")
}
_DOLLARS_PARLAY = {
    "legs": _dollars("Each leg's price", "A leg's fair price is the win probability you entered."),
    "combined": _dollars(
        "The parlay price", "Its fair price is the product of the probabilities you entered."
    ),
}
_DOLLARS_CLV = {
    "price": _dollars("The price you took", "The fair price is the no-vig closing probability."),
    "closing_price": _dollars(
        "The closing price", "The fair price is the no-vig closing probability."
    ),
}

# ------------------------------------------------------- open scorecards (F12)
_AT_FLAG = (
    "Worked out from the archive capture that first flagged this price, as the value screen did."
)
_WITHHELD = "It is withheld (empty) below the series' minimum number of records or games."
_GAME_CI = (
    "95% interval = mean +/- 1.96 x the larger of the independent and the game-clustered "
    "standard error."
)
_GAME_WILSON = (
    "95% interval = the Wilson interval at a size divided by the design effect of games "
    "with several records."
)

_SCORECARD_FLAG = {
    **_VALUE,
    "line": _t(
        "Line of the outcome",
        "The outcome's own line: for an away spread it is the negative of the home line.",
        "The result is graded on this line. A moneyline has no line.",
        "Line = the compared line, with its sign turned for the away side of a spread.",
    ),
    "closing_probability": _t(
        "Closing no-vig probability",
        "The average no-vig probability of this outcome at the closing capture, on the same line.",
        "Every usable book at the close counts, the flagged book included; at least two are "
        "needed.",
        "For each book: implied probability / sum of its implied probabilities. "
        "Closing probability = mean over the books. " + _AMERICAN,
    ),
    "closing_books": _t(
        "Books at the close",
        "How many books went into the closing probability.",
        "Empty when there is no closing probability.",
        "Books = the number of usable books quoting the same line at the closing capture. "
        + _FRESH,
    ),
    "clv": _t(
        "Closing line value",
        "How the flagged price compares with the closing no-vig probability.",
        "Above zero means the price was better than the close. It is not a measured return.",
        "CLV = decimal price x closing probability - 1, rounded to 6 places.",
    ),
    "beat_close": _t(
        "Beat the close",
        "Whether the flagged price was better than the closing no-vig probability.",
        "Empty when there is no closing probability.",
        "Beat the close = CLV above 0.",
    ),
    "closing_reason": _t(
        "Why there is no close",
        "Why no closing probability was worked out, or empty when there is one.",
        "No closing capture, the line not quoted at the close, or fewer than two books there.",
        "Reason = the first check that failed, in that order.",
    ),
    "result": _t(
        "Result",
        "Won, lost or push on the outcome's own line, against the data provider's final score.",
        "Empty while there is no final score.",
        "Result = the outcome graded on its line with the final home and away scores.",
    ),
}


def _figure_texts(
    prefix: str, what: str, mean_name: str, mean_formula: str, rate: bool
) -> dict[str, Text]:
    ci = _GAME_WILSON if rate else _GAME_CI
    return {
        f"{prefix}_n": _t(
            f"Records in the {what}",
            f"How many of the series' records the {what} is worked out from.",
            "Records without the needed value are left out.",
            f"Records = the number of records with a {what} value.",
        ),
        f"{prefix}_games": _t(
            f"Games in the {what}",
            "How many games those records come from.",
            "Records of one game share its result and its close, so games are counted too.",
            "Games = the number of different games among those records.",
        ),
        f"{prefix}_{'rate' if rate else 'mean'}": _t(
            mean_name,
            f"The {what} over the series' records.",
            _WITHHELD,
            mean_formula,
        ),
        f"{prefix}_ci_low": _t(
            f"Low end of the 95% interval of the {what}",
            f"The lower bound of the 95% interval of the {what}.",
            _WITHHELD,
            ci,
        ),
        f"{prefix}_ci_high": _t(
            f"High end of the 95% interval of the {what}",
            f"The upper bound of the 95% interval of the {what}.",
            _WITHHELD,
            ci,
        ),
    }


def _tally(name: str, one: str) -> Text:
    return _t(
        name,
        one,
        "It is a count of stored records; nothing is estimated.",
        f"{name} = a count of the records.",
    )


_SCORECARD_SUMMARY = {
    "records": _tally("Records", "How many records the series holds."),
    "games": _t(
        "Games",
        "How many games the series' records come from.",
        "A game can hold several records, one per outcome flagged.",
        "Games = the number of different games among the records.",
    ),
    "min_sample": _t(
        "Fewest records for a figure",
        "A figure is shown only when at least this many records go into it.",
        "It is a fixed rule of the series, not a result.",
        "Fewest records = the rule's setting, as given.",
    ),
    "min_games": _t(
        "Fewest games for a figure",
        "A figure is shown only when its records come from at least this many games.",
        "It is a fixed rule of the series, not a result.",
        "Fewest games = the rule's setting, as given.",
    ),
    "confidence_level": _t(
        "Confidence level",
        "The level of every interval of the series.",
        "It is a fixed rule, not a result.",
        "Confidence level = 0.95 for z = 1.96.",
    ),
    **_figure_texts(
        "edge",
        "edge at the flag",
        "Mean edge at the flag",
        "Mean edge = the sum of the records' edges / their number.",
        rate=False,
    ),
    **_figure_texts(
        "clv",
        "closing line value",
        "Mean closing line value",
        "Mean CLV = the sum of the records' CLV / their number.",
        rate=False,
    ),
    **_figure_texts(
        "beat",
        "share that beat the close",
        "Share that beat the close",
        "Share = records with CLV above 0 / records with a CLV.",
        rate=True,
    ),
    "beat_count": _tally("Records that beat the close", "How many records had a CLV above zero."),
    "won": _tally("Won", "How many records were graded won."),
    "lost": _tally("Lost", "How many records were graded lost."),
    "push": _tally("Push", "How many records were graded push."),
    "no_result": _tally("No result", "How many records have no result yet."),
    "no_closing_capture": _tally(
        "No closing capture", "How many records have no capture at the close."
    ),
    "line_not_quoted_at_close": _tally(
        "Line not quoted at the close", "How many records' lines no book quoted at the close."
    ),
    "too_few_books_at_close": _tally(
        "Too few books at the close", "How many records had fewer than two books at the close."
    ),
    "bin_low": _t(
        "Bin start",
        "The lowest consensus probability of each calibration bin.",
        "The bins are fixed: 0 to 0.2, 0.2 to 0.4, and so on up to 1.",
        "Bin start = the fixed bin edge, as given.",
    ),
    "bin_high": _t(
        "Bin end",
        "The highest consensus probability of each calibration bin.",
        "A bin holds probabilities below its end; the last bin includes 1.",
        "Bin end = the fixed bin edge, as given.",
    ),
    "bin_n": _tally("Records in the bin", "How many won or lost records fall in each bin."),
    "bin_games": _t(
        "Games in the bin",
        "How many games the records of each bin come from.",
        "Records of one game share its result, so games are counted too.",
        "Games = the number of different games among the bin's records.",
    ),
    "bin_mean_predicted": _t(
        "Mean consensus probability of the bin",
        "The average consensus probability at the flag of each bin's records.",
        _WITHHELD,
        "Mean = the sum of the bin's consensus probabilities / their number.",
    ),
    "bin_won": _tally("Won in the bin", "How many of each bin's records were won."),
    "bin_rate": _t(
        "Observed win share of the bin",
        "The share of each bin's won or lost records that were won.",
        "Compare it with the bin's mean consensus probability. " + _WITHHELD,
        "Win share = won / (won + lost) in the bin.",
    ),
    "bin_ci_low": _t(
        "Low end of the bin's 95% interval",
        "The lower bound of the 95% interval of each bin's win share.",
        _WITHHELD,
        _GAME_WILSON,
    ),
    "bin_ci_high": _t(
        "High end of the bin's 95% interval",
        "The upper bound of the 95% interval of each bin's win share.",
        _WITHHELD,
        _GAME_WILSON,
    ),
}

# ----------------------------------------------------- import-first setup (F14)
_UNIT_SIZE = {
    "unit_size": _t(
        "Suggested unit size",
        "The middle stake of the bets counted: your usual stake, not a limit or a recommendation.",
        "Nothing is saved until you choose Save. It is empty with no stake, or when it would "
        "be below $0.01 or above $1,000,000.",
        "Unit size = the median stake (the mean of the two middle stakes for an even count), "
        "rounded to the cent half up.",
    ),
    "sample_size": _t(
        "Bets counted",
        "How many stakes the suggested unit size is worked out from.",
        "At most your 100 most recent bets in the tracker, or the one slip you pasted.",
        "Bets counted = the number of stakes read.",
    ),
    "reason": _t(
        "Why there is no unit size",
        "Why no unit size was suggested, or empty when there is one.",
        "No stake was read, or the middle stake is below $0.01 or above $1,000,000.",
        "Reason = no stakes when none was read, otherwise out of range when the rounded "
        "median is outside the bounds.",
    ),
}


# ------------------------------------------------------------ bet tags (F15)
_TAG_COUNTED = "Counted bets are a tag's settled bets that are not void and have a recorded amount."
_TAG_RESULTS = {
    "min_settled_bets": _t(
        "Bets needed",
        "How many counted bets a tag needs before its figures are shown.",
        "Below it, results are mostly noise, so they are not shown.",
        "A fixed number of the method.",
    ),
    "tags[*].tag_id": _t(
        "Tag", "The tag these results are for.", "One of your own tags.", "Label = your tag."
    ),
    "tags[*].settled": _t(
        "Settled bets",
        "How many of your settled bets carry this tag.",
        "Void bets and bets without a recorded amount are included here.",
        "Settled = number of settled bets with the tag.",
    ),
    "tags[*].counted": _t(
        "Counted bets",
        "How many of this tag's settled bets the ROI is worked out over.",
        _TAG_COUNTED,
        "Counted = settled bets that are not void, with a profit recorded and a stake above 0.",
    ),
    "tags[*].unpriced": _t(
        "Bets without an amount",
        "How many of this tag's settled bets have no recorded amount.",
        "They are left out of staked, profit and ROI.",
        "Unpriced = settled bets that are not void with no profit recorded or a stake of 0.",
    ),
    "tags[*].status": _t(
        "Enough data",
        "Whether the tag has enough counted bets to show its figures.",
        _TAG_COUNTED,
        "Status = ok when counted >= bets needed, otherwise not enough data.",
    ),
    "tags[*].staked": _t(
        "Staked",
        "The total staked on the tag's counted bets.",
        _TAG_COUNTED,
        "Staked = sum of the counted bets' stakes.",
    ),
    "tags[*].profit": _t(
        "Profit",
        "The total profit of the tag's counted bets.",
        _TAG_COUNTED,
        "Profit = sum of the counted bets' recorded profits.",
    ),
    "tags[*].roi": _t(
        "ROI",
        "Profit as a share of the amount staked on the tag's counted bets.",
        "It describes past bets only and does not predict future results.",
        "ROI = profit / staked, rounded to 6 places.",
    ),
    "tags[*].interval_status": _t(
        "Range shown",
        "Whether the counted bets vary enough to give a range for ROI.",
        "When every bet returned the same share of its stake, the bets give no measure of spread.",
        "Interval status = no spread when every bet's profit equals ROI x its stake, else ok.",
    ),
    "tags[*].roi_low": _t(
        "Low end of the range",
        "The low end of a 95% interval for the tag's ROI.",
        "A wide range means the result could easily be chance; it is never below a loss of all.",
        "Low = max(ROI - 1.96 x standard error, -1), with the standard error of a ratio estimate.",
    ),
    "tags[*].roi_high": _t(
        "High end of the range",
        "The high end of a 95% interval for the tag's ROI.",
        "A wide range means the result could easily be chance.",
        "High = ROI + 1.96 x standard error, with the standard error of a ratio estimate.",
    ),
    "tags[*].clv_sample": _t(
        "Bets with a closing price",
        "How many of the tag's settled bets have a closing price on every leg.",
        "Average CLV is worked out over these, void bets included.",
        "Sample = settled bets with the tag and a CLV.",
    ),
    "tags[*].clv_status": _t(
        "Enough closing prices",
        "Whether enough of the tag's bets have a closing price to show average CLV.",
        "It needs as many bets as the ROI does.",
        "Status = ok when the sample >= bets needed, otherwise not enough data.",
    ),
    "tags[*].avg_clv": _t(
        "Average CLV",
        "The mean closing line value of the tag's bets that have one.",
        "It compares the price you took with the closing price you recorded.",
        "Average CLV = sum of CLVs / sample, rounded to 6 places.",
    ),
}

#: (method id, version) -> output -> text.
OUTPUTS: dict[tuple[str, int], dict[str, Text]] = {
    ("event.score", 1): _EVENT_SCORE,
    ("odds.best_moneyline", 1): _BEST_MONEYLINE,
    ("odds.stale_after", 1): _STALE_AFTER,
    ("odds.book_rows", 1): _BOOK_ROWS,
    ("odds.consensus_line", 1): _CONSENSUS_LINE,
    ("odds.consensus_probability", 1): _CONSENSUS_PROBABILITY,
    ("odds.hold", 1): _HOLD,
    ("odds.best_prices", 1): _BEST_PRICES,
    ("history.points", 1): _HISTORY,
    ("value.best_vs_consensus", 1): _VALUE,
    ("prop.offer_rows", 1): _OFFER_ROWS,
    ("prop.consensus_line", 1): _PROP_CONSENSUS,
    ("prop.best_prices", 1): _PROP_BEST,
    ("prop.game_log", 1): _GAME_LOG,
    ("prop.grading_line", 1): _GRADING,
    ("prop.hit_rate", 1): _HIT_RATE,
    ("prop.averages", 1): _AVERAGES,
    ("prop.board_hit_rate", 1): _BOARD_HIT_RATE,
    ("tracker.entered", 1): _ENTERED,
    ("tracker.parlay_price", 1): _PARLAY_PRICE,
    ("tracker.shown_price", 1): _SHOWN_PRICE,
    ("tracker.potential", 1): _POTENTIAL,
    ("tracker.unsettled", 1): _UNSETTLED,
    ("tracker.settle_single", 1): _SETTLE_SINGLE,
    ("tracker.settle_parlay", 1): _SETTLE_PARLAY,
    ("tracker.imported_settlement", 1): _IMPORTED,
    ("tracker.shown_money", 1): _SHOWN_MONEY,
    ("tracker.bet_clv", 1): _BET_CLV,
    ("tracker.leg_clv", 1): _LEG_CLV,
    ("tracker.summary", 1): _SUMMARY,
    ("tracker.analytics", 1): _ANALYTICS,
    ("calc.convert", 1): _CONVERT,
    ("calc.no_vig", 1): _NO_VIG,
    ("calc.ev", 1): _EV,
    ("calc.parlay", 1): _PARLAY,
    ("calc.clv", 1): _CLV,
    # F01 to F06, in the order they were merged.
    ("check.leg", 1): _CHECK_LEG,
    ("check.unpriced_leg", 1): _CHECK_UNPRICED,
    ("check.slip", 1): _CHECK_SLIP,
    ("archive.placement_prices", 1): _PLACEMENT,
    ("leak.week", 1): _LEAK_WEEK,
    ("records.tax_year", 1): _TAX_YEAR,
    ("records.loss_estimate", 1): _LOSS_ESTIMATE,
    ("dollars.best_moneyline", 1): _DOLLARS_BEST_MONEYLINE,
    ("dollars.book_rows", 1): _DOLLARS_BOOK_ROWS,
    ("dollars.value_row", 1): _DOLLARS_VALUE_ROW,
    ("dollars.prop_offers", 1): _DOLLARS_PROP_OFFERS,
    ("dollars.bet_price", 1): _DOLLARS_BET_PRICE,
    ("dollars.bet_legs", 1): _DOLLARS_BET_LEGS,
    ("dollars.calc_convert", 1): _DOLLARS_CONVERT,
    ("dollars.calc_no_vig", 1): _DOLLARS_NO_VIG,
    ("dollars.calc_ev", 1): _DOLLARS_EV,
    ("dollars.calc_parlay", 1): _DOLLARS_PARLAY,
    ("dollars.calc_clv", 1): _DOLLARS_CLV,
    # F09.
    ("value.consensus_stress", 1): _CONSENSUS_STRESS,
    # F10.
    ("prop.trend_stress", 1): _TREND_STRESS,
    # F12.
    ("scorecard.value_flag", 1): _SCORECARD_FLAG,
    ("scorecard.series_summary", 1): _SCORECARD_SUMMARY,
    # F14.
    ("onboarding.unit_size", 1): _UNIT_SIZE,
    # F15.
    ("tracker.tag_results", 1): _TAG_RESULTS,
}

#: The answer for a stored figure whose computation was not recorded (P0.2's markers).
MARKERS: dict[str, Text] = {
    "method_not_recorded": _t(
        "Not recorded",
        "OddVex did not keep a record of how this figure was worked out.",
        "It was saved before records were kept, so its method and time cannot be shown.",
        "None.",
    ),
    "stored_value_differs": _t(
        "Record does not match",
        "The record kept for this figure no longer describes the stored value.",
        "The bet was changed after it was recorded, so no method or time is claimed for it.",
        "None.",
    ),
}
