"""The registered methods (P0.2): every calculation behind an in-scope number.

Each registration names a pure function of ``quant``, its data inputs, its outputs, a one
sentence summary and a seeded sampler for its digest. ``quant`` never imports this module.
To change what a method computes, register a new version (see ``docs/features/p0-2.md``).
"""

from __future__ import annotations

import random
from typing import Any

from ..quant import calculators as calc
from ..quant import checkbet, dollars, leak, market, onboarding, placement, props, records
from ..quant import scorecard as sc
from ..quant import tag_results as tr
from ..quant import tracker_bets as t
from . import samplers as s
from .registry import Method, register


def _market(rng: random.Random) -> str:
    return str(s.pick(rng, ("moneyline", "spread", "total")))


def _priced(rng: random.Random) -> dict[str, Any]:
    chosen = _market(rng)
    keys = ("home", "away", "draw") if chosen == "moneyline" and s.chance(rng, 0.2) else None
    return {"quotes": s.quotes(rng, chosen, keys), "clock": s.clock(rng), "market": chosen}


def _value_sample(rng: random.Random) -> dict[str, Any]:
    while True:
        drawn = _priced(rng)
        drawn["clock"]["threshold_status"] = "upcoming"
        drawn["clock"]["stale_after_seconds"] = 900
        found = market.value_candidates(drawn["quotes"], drawn["clock"], drawn["market"])
        if found:
            line, keys, outcome = found[int(rng.random() * len(found))]
            return {**drawn, "line": line, "keys": keys, "outcome": outcome}


_M = (
    Method(
        "event.score",
        1,
        market.event_score,
        ("event",),
        ("home", "away"),
        "The provider's score of the event, shown as given; null for both sides before it starts.",
        lambda rng: {"event": s.event(rng)},
    ),
    Method(
        "odds.best_moneyline",
        1,
        market.best_moneyline,
        ("event", "quotes", "clock"),
        ("home", "away", "draw", "home_book", "away_book", "draw_book"),
        "Highest moneyline price per side among open, non-stale books quoting every side; the "
        "first book in provider order wins a tie; null for a final event.",
        lambda rng: {"event": s.event(rng), "quotes": s.quotes(rng), "clock": s.clock(rng)},
    ),
    Method(
        "odds.stale_after",
        1,
        market.stale_after,
        ("clock",),
        ("stale_after_seconds",),
        "The stale threshold for the event's status: a configured setting, shown as given.",
        lambda rng: {"clock": s.clock(rng)},
    ),
    Method(
        "odds.book_rows",
        1,
        market.book_rows,
        ("quotes", "clock"),
        ("book_keys", "stale", "outcome_keys", "is_best", "lines", "prices"),
        "Each book's quote as given, with its staleness and whether each price is the best "
        "among open, non-stale books on the consensus line.",
        _priced,
    ),
    Method(
        "odds.consensus_line",
        1,
        market.market_consensus_line,
        ("quotes", "clock"),
        ("line",),
        "Most common line among open, non-stale books; a tie goes to the line nearest the "
        "median, then the lower one; null for moneyline.",
        _priced,
    ),
    Method(
        "odds.consensus_probability",
        1,
        market.consensus_probability,
        ("quotes", "clock"),
        ("books_used", "outcome_keys", "probabilities"),
        "Mean of each compared book's multiplicative no-vig probability per outcome, rounded "
        "to 6 places, over open, non-stale books on the consensus line.",
        _priced,
    ),
    Method(
        "odds.hold",
        1,
        market.hold,
        ("quotes",),
        ("book_keys", "holds"),
        "Each priced book's hold, 1 - 1/sum(implied probabilities), rounded to 6 places.",
        lambda rng: {"quotes": s.quotes(rng, _market(rng))},
    ),
    Method(
        "odds.best_prices",
        1,
        market.best_prices,
        ("quotes", "clock"),
        ("outcome_keys", "book_keys", "prices", "lines"),
        "Highest price per outcome among open, non-stale books on the consensus line; the "
        "first book in provider order wins a tie.",
        _priced,
    ),
    Method(
        "history.points",
        1,
        market.history_points,
        ("series",),
        ("book_keys", "outcome_keys", "timestamps", "lines", "prices"),
        "Each recorded price and line of each book and outcome, shown as given.",
        lambda rng: {"series": s.series(rng)},
    ),
    Method(
        "value.best_vs_consensus",
        1,
        market.value_best_vs_consensus,
        ("quotes", "clock"),
        (
            "book_key",
            "outcome_key",
            "line",
            "best_price",
            "consensus_probability",
            "books_in_consensus",
            "edge",
            "breakeven_probability",
            "stale_after_seconds",
        ),
        "The best open, non-stale price of an outcome against the mean no-vig probability of "
        "at least two other books on the same line, and its expected value per unit staked "
        "if that mean were the true probability.",
        _value_sample,
    ),
    Method(
        "value.consensus_stress",
        1,
        market.value_consensus_stress,
        ("quotes", "clock"),
        (
            "best_book_key",
            "as_of",
            "book_keys",
            "roles",
            "last_updated",
            "age_seconds",
            "no_vig_probabilities",
            "best_without_keys",
            "consensus_without",
            "edge_without",
            "erases",
            "coverage_min_books",
            "thin_coverage",
            "one_book_erases",
            "fragile",
        ),
        "Every book in a value row's comparison, the best-priced book included: each quote's "
        "age and no-vig probability, and the best book, consensus and edge recomputed with "
        "that book removed; coverage is thin below 4 consensus books, and the comparison is "
        "fragile when thin or when one removal leaves no edge above 0.",
        _value_sample,
    ),
)


def _offers(rng: random.Random) -> dict[str, Any]:
    return {"offers": s.offers(rng), "clock": s.clock(rng)}


def _selection(rng: random.Random) -> dict[str, Any]:
    return {
        "window": s.pick(rng, ("5", "10", "20", "season")),
        "split": s.pick(rng, ("all", "home", "away", "vs_opponent")),
        "opponent": s.pick(rng, ("team_a", "team_b", None)),
    }


_P = (
    Method(
        "prop.offer_rows",
        1,
        props.offer_rows,
        ("offers", "clock"),
        ("book_keys", "stale", "best_over_marks", "best_under_marks", "lines", "over", "under"),
        "Each book's prop offer as given, with its staleness and whether its over and under "
        "are the best among open, non-stale offers on the consensus line.",
        _offers,
    ),
    Method(
        "prop.consensus_line",
        1,
        props.offers_consensus_line,
        ("offers", "clock"),
        ("line",),
        "Most common line among open, non-stale prop offers; a tie goes to the line nearest "
        "the median, then the lower one.",
        _offers,
    ),
    Method(
        "prop.best_prices",
        1,
        props.best_prices,
        ("offers", "clock"),
        ("over", "under", "over_book", "under_book"),
        "Highest over and under price among open, non-stale offers on the consensus line; "
        "the first book in provider order wins a tie.",
        _offers,
    ),
    Method(
        "prop.game_log",
        1,
        props.game_log,
        ("log",),
        ("event_ids", "values"),
        "The player's games in the chosen split, cut to the most recent window, with the "
        "stat value as given.",
        lambda rng: {"log": s.game_log(rng), **_selection(rng)},
    ),
    Method(
        "prop.grading_line",
        1,
        props.grading_line,
        ("offers", "clock", "log"),
        ("line",),
        "The consensus line; without one, the season median truncated to a whole number plus 0.5.",
        lambda rng: {**_offers(rng), "log": s.game_log(rng)},
    ),
    Method(
        "prop.hit_rate",
        1,
        props.player_hit_rate,
        ("offers", "clock", "log"),
        ("over_count", "under_count", "pushes", "sample_size", "rate", "ci_low", "ci_high"),
        "Share of the selected games above the grading line, pushes excluded, with a 95% "
        "Wilson interval (z = 1.96), rounded to 4 places.",
        lambda rng: {**_offers(rng), "log": s.game_log(rng), **_selection(rng)},
    ),
    Method(
        "prop.averages",
        1,
        props.averages,
        ("log",),
        ("window", "season", "home", "away", "vs_opponent"),
        "Means of the stat, rounded to 2 places, over the selected games, the season, home "
        "games, away games and games against the next opponent.",
        lambda rng: {"log": s.game_log(rng), **_selection(rng)},
    ),
    Method(
        "prop.board_hit_rate",
        1,
        props.board_hit_rate,
        ("offers", "clock", "recent_values"),
        ("rate", "over_count", "sample_size"),
        "Share of the player's last 10 listed games above the consensus line, pushes "
        "excluded, rounded to 4 places; null with no consensus line.",
        lambda rng: {**_offers(rng), "recent_values": [e[3] for e in s.game_log(rng)][:10]},
    ),
    Method(
        "prop.trend_stress",
        1,
        props.trend_stress,
        ("offers", "clock", "trend_log"),
        (
            "as_of",
            "line",
            "recent_over_count",
            "recent_sample_size",
            "recent_rate",
            "baseline_over_count",
            "baseline_sample_size",
            "baseline_rate",
            "baseline_ci_low",
            "baseline_ci_high",
            "shared_games",
            "same_games",
            "material_change",
            "loo_flag",
            "loo_rate_low",
            "loo_rate_high",
            "loo_baseline_rate_low",
            "loo_baseline_rate_high",
            "ot_reported",
            "ot_unknown_games",
            "ot_recent_games",
            "ot_baseline_games",
            "ot_recent_over_count",
            "ot_recent_sample_size",
            "ot_recent_rate",
            "ot_baseline_over_count",
            "ot_baseline_sample_size",
            "ot_baseline_rate",
            "ot_flag",
            "verdict",
        ),
        "The hit rate of the selected games beside every logged game in the same split, the "
        "graded games they share, both rates with any one game of the baseline dropped "
        "(recent or older) and without games past regulation, and a verdict from the two "
        "flags; a change is material at 10 percentage points, when no recent game remains, "
        "or when the recent rate no longer sits on the same side of the baseline.",
        lambda rng: {**_offers(rng), "trend_log": s.trend_log(rng), **_selection(rng)},
    ),
)


def _single(rng: random.Random) -> dict[str, Any]:
    result = s.pick(rng, ("won", "lost", "push", "void", "half_won", "half_lost", "cashout"))
    return {
        "settlement": {
            "stake": s.money_text(rng),
            "price": s.decimal_text(rng),
            "result": result,
            "cashout_amount": s.money_text(rng) if result == "cashout" else None,
        }
    }


def _parlay(rng: random.Random) -> dict[str, Any]:
    legs = [
        [s.decimal_text(rng), s.pick(rng, ("won", "lost", "push", "void", "half_won", "half_lost"))]
        for _ in range(s.whole(rng, 2, 5))
    ]
    return {"settlement": {"stake": s.money_text(rng), "legs": legs}}


_T = (
    Method(
        "tracker.entered",
        1,
        t.entered,
        ("bet",),
        ("stake", "leg_positions", "leg_lines", "leg_prices", "leg_closing_prices"),
        "The stake, leg lines and leg prices as entered by the user or the sync provider, "
        "each price shown in four notations.",
        lambda rng: {"bet": s.bet(rng)},
    ),
    Method(
        "tracker.parlay_price",
        1,
        t.parlay_price,
        ("pricing",),
        ("odds_decimal",),
        "The product of the leg prices, rounded half up to 6 decimal places, as stored.",
        lambda rng: {"pricing": {"legs": [s.decimal_text(rng) for _ in range(s.whole(rng, 1, 6))]}},
        stored=True,
    ),
    Method(
        "tracker.shown_price",
        1,
        t.shown_price,
        ("price",),
        ("price", "decimal4"),
        "The bet's price in four notations and as decimal odds to 4 places.",
        lambda rng: {"price": s.decimal_text(rng, 1.05, 40.0)},
    ),
    Method(
        "tracker.potential",
        1,
        t.potential,
        ("bet", "price"),
        ("payout", "profit"),
        "Stake times price, and that less the stake, rounded half up to the cent; 0 when the "
        "stake is not above 0.",
        lambda rng: {"bet": s.bet(rng), "price": s.decimal_text(rng, 1.05, 40.0)},
    ),
    Method(
        "tracker.unsettled",
        1,
        t.unsettled,
        ("bet",),
        ("payout", "profit"),
        "No payout or profit is recorded for the bet: it is pending, or it was imported "
        "settled without an amount.",
        lambda rng: {"bet": s.bet(rng)},
    ),
    Method(
        "tracker.settle_single",
        1,
        t.settle_single,
        ("settlement",),
        ("result", "payout", "profit"),
        "Payout and profit of a bet at its own price for its result (half results pay half "
        "the stake at the price; a cash-out returns its amount), rounded half up to the cent.",
        _single,
        stored=True,
    ),
    Method(
        "tracker.settle_parlay",
        1,
        t.settle_parlay_legs,
        ("settlement",),
        ("result", "payout", "profit"),
        "Result, payout and profit of a parlay priced from its legs: pushed and void legs "
        "drop out, the payout is the stake times the unrounded product of the counted legs, "
        "rounded half up to the cent.",
        _parlay,
        stored=True,
    ),
    Method(
        "tracker.imported_settlement",
        1,
        t.imported_settlement,
        ("settlement",),
        ("result", "payout", "profit"),
        "The sync provider's result and amount returned, the amount rounded half up to the "
        "cent, and the profit as that amount less the stake.",
        lambda rng: {
            "settlement": {
                "stake": s.money_text(rng),
                "payout": f"{rng.random() * 900:.4f}",
                "result": s.pick(rng, ("won", "lost", "push")),
            }
        },
        stored=True,
    ),
    Method(
        "tracker.shown_money",
        1,
        t.shown_money,
        ("payout", "profit"),
        ("payout", "profit"),
        "The stored payout and profit, shown as numbers.",
        lambda rng: {"payout": s.money_text(rng), "profit": f"{(rng.random() - 0.5) * 400:.2f}"},
    ),
    Method(
        "tracker.bet_clv",
        1,
        t.bet_clv,
        ("bet",),
        ("clv",),
        "Closing line value of the whole bet: the product of the leg prices over the product "
        "of their closing prices, less 1, rounded to 6 places; null unless every leg has a "
        "closing price.",
        lambda rng: {"bet": s.bet(rng)},
    ),
    Method(
        "tracker.leg_clv",
        1,
        t.leg_clv,
        ("bet",),
        ("clvs",),
        "Closing line value of each leg: its price over its closing price, less 1, rounded "
        "to 6 places.",
        lambda rng: {"bet": s.bet(rng)},
    ),
    Method(
        "tracker.summary",
        1,
        t.summary,
        ("facts",),
        t.SUMMARY_OUTPUTS,
        "Totals and breakdowns over settled bets (void bets out of staked), the mean CLV of "
        "every bet with one, and cumulative profit by UTC settlement date.",
        lambda rng: {"facts": s.facts(rng), "clv_method": "tracker.bet_clv@1"},
    ),
    Method(
        "tracker.analytics",
        1,
        t.analytics,
        ("facts",),
        t.ANALYTICS_OUTPUTS,
        "Groups of settled bets by odds band, UTC weekday placed and UTC month settled, "
        "streaks in settlement order, average stake and odds, CLV and stake buckets.",
        lambda rng: {"facts": s.facts(rng)},
    ),
)

_C = (
    Method(
        "calc.convert",
        1,
        calc.convert,
        ("request",),
        calc.CONVERT_OUTPUTS,
        "The price typed in American, decimal or fractional odds, in the four notations.",
        lambda rng: {"request": s.convert_request(rng)},
    ),
    Method(
        "calc.no_vig",
        1,
        calc.no_vig,
        ("request",),
        calc.NO_VIG_OUTPUTS,
        "Each outcome's implied probability divided by their sum (multiplicative no-vig), its "
        "fair price, the overround and the hold, rounded to 6 places.",
        lambda rng: {"request": s.no_vig_request(rng)},
    ),
    Method(
        "calc.ev",
        1,
        calc.ev,
        ("request",),
        calc.EV_OUTPUTS,
        "Expected profit per unit and for the stake at the price, for the win probability the "
        "user entered, with the break-even probability and the difference between the two.",
        lambda rng: {"request": s.ev_request(rng)},
    ),
    Method(
        "calc.parlay",
        1,
        calc.parlay,
        ("request",),
        calc.PARLAY_OUTPUTS,
        "The product of the counted legs' prices (pushed and void legs drop out), payout and "
        "profit for the stake, and the product of the legs' probabilities when every active "
        "leg has one and the legs are from distinct known events.",
        lambda rng: {"request": s.parlay_request(rng)},
    ),
    Method(
        "calc.clv",
        1,
        calc.clv,
        ("request",),
        calc.CLV_OUTPUTS,
        "The price taken over the closing price, less 1; with the other side's closing price, "
        "the no-vig closing probability, its difference from the implied probability of the "
        "price taken and the EV at the close.",
        lambda rng: {"request": s.clv_request(rng)},
    ),
)


def _check_books(rng: random.Random) -> list[str]:
    return [b for b in ("northline", "cardinal", "summit", "kestrel") if s.chance(rng, 0.4)]


def _check_offered(rng: random.Random) -> int | None:
    return None if s.chance(rng, 0.15) else s.american(rng)


def _check_leg_sample(rng: random.Random) -> dict[str, Any]:
    chosen = _market(rng)
    keys = ("home", "away", "draw") if chosen == "moneyline" and s.chance(rng, 0.2) else None
    quotes = s.quotes(rng, chosen, keys)
    names = keys or (("over", "under") if chosen == "total" else ("home", "away"))
    outcome = str(s.pick(rng, names))
    line: float | None = None
    if chosen == "spread":
        line = float(s.pick(rng, (-4.5, -3.5, -3.0, 3.5, 4.5)))
    elif chosen == "total":
        line = float(s.pick(rng, (210.5, 211.5)))
    return {
        "quotes": quotes,
        "clock": s.clock(rng),
        "books": _check_books(rng),
        "market": chosen,
        "outcome_key": outcome,
        "line": line,
        "offered": _check_offered(rng),
    }


def _check_slip_sample(rng: random.Random) -> dict[str, Any]:
    clock = s.clock(rng)
    legs: list[dict[str, Any]] = []
    for _ in range(s.whole(rng, 1, 4)):
        event = f"e{s.whole(rng, 1, 5)}"
        if s.chance(rng, 0.8):
            leg = _check_leg_sample(rng)
            leg["clock"] = clock
            if s.chance(rng, 0.3):  # priced from the archive: when its quotes were captured
                leg["captured_at"] = s.time_before(rng, 1800)
            legs.append({"event_id": event, "games": [event], **leg})
        else:
            games = [f"e{s.whole(rng, 1, 5)}" for _ in range(s.whole(rng, 0, 2))]
            legs.append({"event_id": None, "games": games, "offered": _check_offered(rng)})
    rule = str(s.pick(rng, ("product_of_legs", "product_of_legs", "slip_total", "unclear")))
    stated = s.whole(rng, 1, 4) if s.chance(rng, 0.2) else None
    return {
        "legs": legs,
        "clock": {"now": clock["now"]},
        "offered_total": s.american(rng) if rule == "slip_total" else None,
        "offered_rule": rule,
        "stated_legs": stated,
        "parlay_stated": rule == "slip_total" or s.chance(rng, 0.2),
    }


_F01 = (
    Method(
        "check.leg",
        1,
        checkbet.check_leg,
        ("quotes", "clock", "books"),
        checkbet.LEG_OUTPUTS,
        "One bet slip leg against the open, non-stale books quoting its exact line: the mean "
        "multiplicative no-vig probability of the outcome over at least 3 books (6 places) "
        "and its price, the best price overall and at the user's books (the first book in "
        "provider order wins a tie), and 100 x (1 - offered decimal x that probability), "
        "to the cent.",
        _check_leg_sample,
    ),
    Method(
        "check.unpriced_leg",
        1,
        checkbet.check_unpriced_leg,
        (),
        checkbet.LEG_OUTPUTS,
        "A bet slip leg that is not priced: its offered price in four notations and its "
        "selection as read; every other output is null.",
        lambda rng: {
            "offered": _check_offered(rng),
            "outcome_key": s.pick(rng, ("home", "away", "over", None)),
            "line": s.pick(rng, (None, -3.5, 221.5)),
        },
    ),
    Method(
        "check.slip",
        1,
        checkbet.check_slip,
        ("legs", "clock"),
        checkbet.SLIP_OUTPUTS,
        "A parlay of legs in different games: the product of the legs' fair probabilities "
        "(6 places) and its price, the fewest books behind any leg's fair probability, the "
        "oldest of the legs' times (a leg's archive capture time, else the instant it is "
        "priced at), the offered price (the slip's total, or the product of the legs' "
        "prices) and 100 x (1 - offered decimal x that probability), to the cent; "
        "not priced when two legs may share a game or a leg is not priced, or when the legs "
        "read are not the slip it states (another leg count, or a parlay with one leg).",
        _check_slip_sample,
    ),
)

for _method in (*_M, *_P, *_T, *_C, *_F01):
    register(_method)

#: F03: the best price at placement of a stored bet's legs, and the Leak Report's week.
_F03 = (
    Method(
        "archive.placement_prices",
        1,
        placement.placement_prices,
        ("legs", "book_ids", "sportsbooks"),
        placement.PLACEMENT_PRICES_OUTPUTS,
        "Per leg, from the archived quotes as of placement: the highest open, non-stale price "
        "for the leg's outcome (on its line for spread and total) overall and at the user's "
        "books, the first book in provider order winning a tie; otherwise why it cannot be "
        "priced.",
        lambda rng: s.placement_legs(rng),
    ),
    Method(
        "leak.week",
        1,
        leak.week,
        ("bets", "book_ids", "sportsbooks"),
        leak.WEEK_OUTPUTS,
        "For one week of the user's bets: dollars paid above the best price at the user's "
        "books at placement (single bets, stake times one less the price over the best, never "
        "below 0, to the cent), CLV against the best price at those books at the last pregame "
        "capture, and results by bet type, each rate with its sample and a 95% interval from "
        "10 bets.",
        lambda rng: s.leak_bets(rng),
    ),
)

for _method in _F03:
    register(_method)

# ------------------------------------------------------------- records (F05)
_R = (
    Method(
        "records.tax_year",
        1,
        records.tax_year,
        ("wagers", "statements", "period", "clock"),
        records.TAX_YEAR_OUTPUTS,
        "Winnings, losses and net of the settled bets whose settlement date (placement when "
        "there is none) in the chosen time zone falls in the tax year, by sportsbook and "
        "day, in exact cents; each statement-covered day compared with the tracker; and the "
        "runs of days no statement covers up to today.",
        lambda rng: {
            "wagers": s.record_wagers(rng),
            "statements": s.record_statements(rng),
            "period": s.record_period(rng),
            "clock": s.record_clock(rng),
        },
    ),
    Method(
        "records.loss_estimate",
        1,
        records.loss_estimate,
        ("wagers", "period", "rules"),
        records.LOSS_ESTIMATE_OUTPUTS,
        "The lesser of the rule's loss fraction times the tax year's losses, rounded half up "
        "to the cent, and its winnings, over the same bets as records.tax_year; nothing "
        "when no rule covers the year.",
        lambda rng: {
            "wagers": s.record_wagers(rng),
            "period": s.record_period(rng),
            "rules": s.record_rules(rng),
        },
    ),
)

for _method in _R:
    register(_method)

_DOLLARS_RULE = (
    "Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x "
    "d), exact arithmetic rounded once half up to the cent"
)

# F06 Dollar View: each runs its screen's calculation on the same inputs and restates its
# prices; ``p`` is the exact value of the fair probability the screen works with (the
# printed consensus on the board screens, unrounded on the calculators), never a figure
# rounded for print and used again (``quant/dollars.py``).
_D = (
    Method(
        "dollars.best_moneyline",
        1,
        dollars.best_moneyline,
        ("event", "quotes", "clock"),
        ("home", "away", "draw"),
        f"{_DOLLARS_RULE}, for each side's best moneyline price against the moneyline "
        "consensus of the same quotes (at least 2 books); null for a final event.",
        lambda rng: {"event": s.event(rng), "quotes": s.quotes(rng), "clock": s.clock(rng)},
    ),
    Method(
        "dollars.book_rows",
        1,
        dollars.book_rows,
        ("quotes", "clock"),
        ("rows", "consensus", "best"),
        f"{_DOLLARS_RULE}, for every quoted price, each consensus fair price and each best "
        "price against the consensus of the compared books (at least 2); a quote outside "
        "the comparison is not compared.",
        _priced,
    ),
    Method(
        "dollars.value_row",
        1,
        dollars.value_row,
        ("quotes", "clock"),
        ("best_price",),
        f"{_DOLLARS_RULE}, for a value row's best price against its consensus of the other books.",
        _value_sample,
    ),
    Method(
        "dollars.prop_offers",
        1,
        dollars.prop_offers,
        ("offers", "clock"),
        ("over", "under", "best_over", "best_under"),
        f"{_DOLLARS_RULE}, for each prop over and under and the best of each against the mean "
        "no-vig probability, 6 places, of the compared offers pricing both sides (at least "
        "2).",
        _offers,
    ),
    Method(
        "dollars.bet_price",
        1,
        dollars.bet_price,
        ("price",),
        ("price",),
        f"{_DOLLARS_RULE}, for a bet's shown price; no cost: Dollar View does not compare a "
        "tracked bet with a placement-time consensus (OQ-75).",
        lambda rng: {"price": s.decimal_text(rng, 1.05, 40.0)},
    ),
    Method(
        "dollars.bet_legs",
        1,
        dollars.bet_legs,
        ("bet",),
        ("legs", "closing_legs"),
        f"{_DOLLARS_RULE}, for each leg's price and closing price as entered; no cost: "
        "Dollar View does not compare a tracked bet with a placement-time consensus (OQ-75).",
        lambda rng: {"bet": s.bet(rng)},
    ),
    Method(
        "dollars.calc_convert",
        1,
        dollars.calc_convert,
        ("request",),
        ("price",),
        f"{_DOLLARS_RULE}, for the price typed; there is no fair price to compare.",
        lambda rng: {"request": s.convert_request(rng)},
    ),
    Method(
        "dollars.calc_no_vig",
        1,
        dollars.calc_no_vig,
        ("request",),
        ("prices", "fair_prices"),
        f"{_DOLLARS_RULE}, for each fair price shown, from the exact decimal it is built from "
        "(p = 1/that decimal), and for each price typed against it.",
        lambda rng: {"request": s.no_vig_request(rng)},
    ),
    Method(
        "dollars.calc_ev",
        1,
        dollars.calc_ev,
        ("request",),
        ("price",),
        f"{_DOLLARS_RULE}, for the price typed against the win probability entered.",
        lambda rng: {"request": s.ev_request(rng)},
    ),
    Method(
        "dollars.calc_parlay",
        1,
        dollars.calc_parlay,
        ("request",),
        ("legs", "combined"),
        f"{_DOLLARS_RULE}, for each leg against its entered win probability and for the "
        "exact product of the counted legs against the exact product of their entered "
        "probabilities.",
        lambda rng: {"request": s.parlay_request(rng)},
    ),
    Method(
        "dollars.calc_clv",
        1,
        dollars.calc_clv,
        ("request",),
        ("price", "closing_price"),
        f"{_DOLLARS_RULE}, for the price taken and the closing price against the unrounded "
        "no-vig closing probability.",
        lambda rng: {"request": s.clv_request(rng)},
    ),
)

for _method in _D:
    register(_method)


def _flag_sample(rng: random.Random) -> dict[str, Any]:
    """A value flag as the scorecard builder selects it, with a close and a final score
    that are each sometimes missing."""
    drawn = _value_sample(rng)
    keys = tuple(drawn["keys"].split("|"))
    closing = None
    if s.chance(rng, 0.8):
        quotes = drawn["quotes"] if s.chance(rng, 0.4) else s.quotes(rng, drawn["market"], keys)
        closing = {"captured_at": s.iso(s.NOW), "quotes": quotes, "clock": drawn["clock"]}
    final = (
        {"home": s.whole(rng, 0, 130), "away": s.whole(rng, 0, 130)} if s.chance(rng, 0.8) else None
    )
    return {
        "flag": {
            "market": drawn["market"],
            "keys": drawn["keys"],
            "outcome": drawn["outcome"],
            "group_line": drawn["line"],
            "flagged": {
                "captured_at": s.iso(s.NOW),
                "quotes": drawn["quotes"],
                "clock": drawn["clock"],
            },
            "closing": closing,
            "final": final,
        }
    }


def _facts_sample(rng: random.Random) -> dict[str, Any]:
    """Records of a series: some games hold several, some records have no close or no
    result, and the sample is sometimes large enough for every figure."""
    facts: list[list[Any]] = []
    games = s.whole(rng, 1, 45)
    record = 0
    for game in range(1, games + 1):
        for _ in range(s.whole(rng, 1, 3)):
            record += 1
            probability = round(0.05 + rng.random() * 0.9, 6)
            has_close = s.chance(rng, 0.85)
            facts.append(
                [
                    record,
                    game,
                    probability,
                    round(rng.random() * 0.08, 6),
                    round(rng.random() * 0.1 - 0.05, 6) if has_close else None,
                    s.pick(rng, ("won", "lost", "lost", "won", "push", None)),
                    None if has_close else s.pick(rng, sc.CLOSING_REASONS),
                ]
            )
    return {"facts": facts, "min_sample": 30, "min_games": 30, "z": 1.96}


_S = (
    Method(
        "scorecard.value_flag",
        1,
        sc.value_flag_v1,
        ("flag",),
        sc.VALUE_FLAG_OUTPUTS,
        "A value flag as value.best_vs_consensus@1 computed it at the archive capture that "
        "first flagged it; the mean no-vig probability of the outcome over every usable "
        "book on the same line at the closing capture (at least 2) and the price's CLV "
        "against it, decimal price times that probability less 1, rounded to 6 places; "
        "and the result, graded on the outcome's own line against the final score.",
        _flag_sample,
        stored=True,
    ),
    Method(
        "scorecard.series_summary",
        1,
        sc.series_summary_v1,
        ("facts",),
        sc.SERIES_SUMMARY_OUTPUTS,
        "Counts of a series' records and games; the mean edge at the flag and mean CLV with "
        "95% intervals from the larger of the independent and the game-clustered standard "
        "error; the share that beat the close and the observed win share per bin of "
        "predicted probability with Wilson intervals at a design-effect-adjusted size; each "
        "withheld below 30 records or 30 games; rounded to 6 places.",
        _facts_sample,
    ),
)

# ------------------------------------------------------- open scorecards (F12)
for _method in _S:
    register(_method)


# --------------------------------------------------- import-first setup (F14)


def _stakes_sample(rng: random.Random) -> dict[str, Any]:
    return {"stakes": [s.money_text(rng) for _ in range(s.whole(rng, 0, 100))]}


_F14 = (
    Method(
        "onboarding.unit_size",
        1,
        onboarding.unit_size,
        ("stakes",),
        onboarding.UNIT_SIZE_OUTPUTS,
        "The median of the stakes (the mean of the two middle stakes when the count is "
        "even), rounded to the cent half up; null below 0.01 or above 1,000,000, and with "
        "no stake.",
        _stakes_sample,
    ),
)

for _method in _F14:
    register(_method)


# ------------------------------------------------------------- bet tags (F15)
#: Bet tags (F15): results by tag, per request (not stored).
_TAGS = (
    Method(
        "tracker.tag_results",
        1,
        tr.tag_results,
        ("lines", "tags"),
        tr.OUTPUTS,
        "Per tag, over its settled bets that are not void and have a recorded amount: from 30 "
        "of them, staked, profit, ROI and a 95% normal (delta-method) interval for ROI, "
        "floored at -1 and null when every bet returned the same share of its stake; from 30 "
        "settled bets with a CLV, the mean CLV, rounded to 6 places.",
        s.tag_lines,
    ),
)

for _method in _TAGS:
    register(_method)
