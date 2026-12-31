# Quant methodology

How every number OddVex shows is calculated. The code is `src/oddvex_api/quant/` (pure
functions, no I/O) and the tests are `tests/quant/`.

**OddVex claims no predictive edge.** Nothing here forecasts a result. The calculators
transform prices and count past outcomes. Where a calculation needs a win probability, the
user supplies it. All sports data in the current build is synthetic.

## Conventions

- Decimal odds `d` are the internal representation: total return per 1 staked, `d > 1`.
- Prices and money use `Decimal`. Money is rounded to cents, half up, at the end of a
  calculation. Probabilities are floats.
- Ratios are fractions (`0.05` = 5%) unless a field is named `..._percent`.
- Invalid input raises a validation error rather than being coerced: American odds strictly
  between -100 and +100, decimal odds `<= 1`, probabilities outside the open interval `(0, 1)`,
  non-positive stakes.

## Odds conversion

| From | To decimal |
| --- | --- |
| American `a >= +100` | `d = 1 + a/100` |
| American `a <= -100` | `d = 1 + 100/|a|` |
| Fractional `n/m` | `d = 1 + n/m` |

Back to American: `(d - 1) * 100` when `d >= 2`, otherwise `-100 / (d - 1)`, rounded to the
nearest whole number. Even money is always written `+100`. Back to fractional: the reduced
fraction closest to `d - 1` with a denominator of at most 100 (so `5/2`, `10/11`).

Limitation: American and fractional displays are rounded, so a round trip through them can
differ from the stored decimal in the last digit.

## Implied probability

`p_implied = 1 / d`. This includes the bookmaker's margin, so the implied probabilities of a
market add up to more than 1.

## No-vig (margin removal)

For a market with prices `d_1 ... d_n` (two-way, three-way or n-way):

```
q_i       = 1 / d_i
booksum   = sum(q_i)
overround = booksum - 1
hold      = 1 - 1 / booksum
fair_i    = q_i / booksum          (proportional / multiplicative method)
```

Check: `-110 / -110` gives `q = 0.5238` each, overround `4.76%`, hold `4.55%`, fair `50% / 50%`.

Limitations: the proportional method assumes the margin is spread in proportion to each
outcome's implied probability. Real books often load more margin on longshots, so the
proportional result tends to overstate longshots slightly. Other methods (additive, power,
Shin) exist and are not implemented. A no-vig probability is the market's own estimate with
the margin removed. It is not a forecast and not OddVex's opinion.

## Consensus and best price

Used on the odds screen and prop board.

- A quote is **stale** when it is older than the threshold (120 s live, 15 min pre-game by
  default, both configurable).
- Only books that are open and not stale are **usable**.
- For spread and total, the **consensus line** is the most common line among usable books
  (ties: nearest the median, then the lower line). Prices are only compared between books on
  that line, because a price at a different line is a different bet.
- **Best price** per outcome is the highest decimal price among those books.
- **Consensus probability** per outcome is the mean of each of those books' no-vig probability.
- **Hold** is shown per book for any book with a full set of prices.

Limitation: an unweighted mean treats every book alike. With few usable books the consensus is
noisy; `books_used` is always returned so that can be shown.

## Expected value

For a win probability `p` supplied by the user and decimal price `d`:

```
EV per unit = p * (d - 1) - (1 - p)
EV%         = EV per unit * 100
break-even  = 1 / d
edge        = p - break-even
```

Check: `+150` (`d = 2.5`) at `p = 0.45` gives `0.45 * 1.5 - 0.55 = +0.125`, or `+12.5%`.

Limitation: EV is exactly as reliable as `p`. OddVex does not estimate `p`. A small error in
`p` moves EV a lot, and positive EV on paper does not mean a bet will win.

## Payout, profit, ROI

```
payout = stake * d            profit = stake * (d - 1)
ROI    = total profit / total staked
```

In the tracker summary, totals cover settled bets only and void bets are left out of
`staked`. ROI is undefined (`null`) when nothing was staked.

## Closing line value

Price-based, for a price taken `d_bet` and the closing price of the same selection `d_close`:

```
CLV = d_bet / d_close - 1
```

When the closing price of the other side of a two-way market is supplied, the close is
de-vigged and two more figures are returned:

```
p_close_fair      = no-vig probability of the selection at the close
probability delta = p_close_fair - 1 / d_bet
EV at close %     = (p_close_fair * d_bet - 1) * 100
```

For a multi-leg bet, CLV uses the product of the leg prices against the product of the
closing prices, and only when every leg has a closing price.

Limitations: closing prices are entered by the user or the import source and are not verified.
The price-based figure still contains the closing margin. CLV describes price quality over
many bets; it says nothing about whether one bet wins. "EV at close" treats the no-vig close as
the true probability, which is an assumption.

## Historical hit rate

For past stat values `x_1 ... x_n` and a line `L`:

- `x > L` is an over, `x < L` an under, `x = L` a **push**.
- Pushes are excluded: `sample = overs + unders`, `rate = overs / sample`.
- The interval is the Wilson score interval at `z = 1.96` (about 95%):

```
centre = (p + z^2 / 2n) / (1 + z^2 / n)
half   = z * sqrt(p(1 - p)/n + z^2 / 4n^2) / (1 + z^2 / n)
```

Check: 7 of 10 gives `[0.397, 0.892]`.

The line used is the current consensus line. If no book is offering the market, the half-point
nearest the season median is used and labelled `line_source: "season_median"`.

Limitations: this is a count of what already happened in a small sample. It is not a
probability of a future result. It ignores opponent strength, minutes, injuries, role changes
and everything else that makes the next game different, and games are not independent draws
from a fixed distribution. The wide interval is the honest summary. Comparing a past rate at
today's line with past games played at other lines is also only approximate.

## Trend stress test

`prop.trend_stress@1` (`quant/props.py`, `trend_stress`; F10, `docs/features/f10.md`) asks how
much the analyzer's recent hit rate depends on one game, and on games that went past
regulation. Every comparison is made on exact fractions (`fractions.Fraction`), never floats;
outputs are rounded to 4 places like `prop.hit_rate`.

- **Recent** `r = h/n`: the analyzer's own window and split, graded on the same line as the
  hit rate (the consensus line, else the season-median half point). Pushes are excluded.
- **Baseline** `b = H/N`: every logged game in the same split (the provider's log, at most 40
  games today, so "season" means "the whole log"), with its 95% Wilson interval. The recent
  games are part of the baseline; `shared_games` counts the graded games in both (by
  position, so two entries of one event are two games).

The threshold is one module constant, read at call time:

```
TREND_MATERIAL_CHANGE = Fraction(1, 10)
```

**Material.** Changing the result from `(r, b)` to `(r2, b2)` is material when any of:

1. no recent game remains (`r2` is undefined);
2. `|r2 - r| >= TREND_MATERIAL_CHANGE` (10 percentage points);
3. the recent rate was above (below) the baseline and is now level with it or below (above):
   the trend is erased.

A dropped or excluded game leaves every sample it is in: a recent game leaves both samples, an
older game leaves the baseline only. The window is never refilled with an older game.

**Leave-one-out** drops every graded game of the baseline, one at a time. Every hit of one
group gives the same pair, and so does every miss, so there are at most four cases (a
denominator of 0 gives an undefined rate):

| Dropped game | Recent | Baseline |
| --- | --- | --- |
| a recent hit (`h > 0`) | `(h-1)/(n-1)` | `(H-1)/(N-1)` |
| a recent miss (`n - h > 0`) | `h/(n-1)` | `H/(N-1)` |
| an older hit (`H - h > 0`) | `h/n` | `(H-1)/(N-1)` |
| an older miss (`(N - n) - (H - h) > 0`) | `h/n` | `H/(N-1)` |

The flag is true when any case is material; it is null with no graded recent game. The member
also shows the range of the recent rate over the two recent cases and the range of the
baseline rate over all cases (each null with one game or none).

**Overtime.** A game that went past regulation (overtime or a shootout, extra innings, extra
time or penalties) is left out of both samples and both rates are recounted; the flag is
`material(r, b, r2, b2)`. The marker comes from the game log (`GameLogEntry.overtime`). If any
game of the baseline has no marker, the check is not made: `reported` is false and every
recount and the flag are null. An unreported marker is never read as "no overtime".

**Verdict**, from the flags only:

| Condition, first that holds | Verdict |
| --- | --- |
| no graded recent game | `no_games` |
| both flags true | `fragile_both` |
| leave-one-out true | `fragile_loo` |
| overtime true | `fragile_ot` |
| overtime not reported | `holds_ot_unknown` |
| otherwise | `holds` |

**At window 5 the leave-one-out flag is decided by the record alone.** For 5 graded games with
a mixed record (`0 < h < 5`), dropping a hit changes the recent rate by `h/5 - (h-1)/4 =
(5-h)/20` and dropping a miss by `h/4 - h/5 = h/20`. The larger is `max(h, 5-h)/20 >= 3/20 =
0.15`, above 0.10, so the flag always fires; only 5 of 5 or 0 of 5 can hold, and only through
rule 3 can they fire. In general the largest single-drop change of a recent rate is
`max(h, n-h)/(n(n-1))`, at least `ceil(n/2)/(n(n-1))`, so the fixed threshold fires for every
mixed record while `n <= 6` (at `n = 6` the smallest is exactly `3/30 = 1/10`). A threshold
that scales with `n` is an open owner question (OQ-95).

Limitations: the same as the hit rate's. The figures describe a small sample of past games;
they are not a probability of a future result. The baseline is the provider's log, not a
calendar season. A game past regulation is left out whole, because no source gives its
regulation-only stat line.

## Parlays

```
combined decimal = product of d_i over the legs still in the parlay
payout           = stake * combined decimal
```

Pushed and void legs drop out (they count as `1.0`). A half-won leg contributes
`1 + (d - 1)/2`, a half-lost leg `0.5`, and any lost leg loses the parlay.

A **combined probability** is only returned when every remaining leg has a user-supplied win
probability *and* every leg is from a different, identified event. It is the product of the leg
probabilities and is labelled "assumes independence". If two legs share an event, or a leg has
no event id, `combined_probability` is `null` and `correlation_warnings` explains why: outcomes
in the same game are correlated, so multiplying them would be wrong.

Limitations: legs from different events can still be correlated (weather, schedule, shared
news). Sportsbooks price same-game parlays with their own correlation models, so the product of
the leg prices is not what a book would pay; the tracker lets a bet carry its own price for
that reason.

## Settlement

| Result | Returned to the bettor |
| --- | --- |
| won | `stake * d` |
| lost | `0` |
| push, void | `stake` |
| half_won | `stake/2 * d + stake/2` |
| half_lost | `stake/2` |
| cashout | the cash-out amount entered |

`profit = returned - stake`. A parlay priced from its legs is settled from the leg results
using the parlay rules above. A bet with its own price is settled at that price.

## Grading a selection from a final score

`quant/grading.py`, `grade_leg(market, outcome_key, line, home_score, away_score, three_way=False)`
returns `won`, `lost` or `push`. It is what `POST /v1/bets/auto-settle` uses to grade a leg; the
payout then comes from the settlement rules above, the same ones a manual settle uses.

| Market | `outcome_key` | `line` | Rule |
| --- | --- | --- | --- |
| moneyline, 2-way | `home`, `away` | ignored | Higher score wins. A tie is a `push` |
| moneyline, 3-way | `home`, `away`, `draw` | ignored | `draw` wins on a tie. `home` and `away` lose on a tie. Never a push |
| spread | `home`, `away` | handicap of the **selected side** | `selected score + line - other score`: positive `won`, negative `lost`, zero `push` |
| total | `over`, `under` | total points | `home + away` against the line; exactly on the line is a `push` |

Conventions:

- **A spread line is from the perspective of the selected side.** "Home -3.5" is
  `outcome_key: "home", line: -3.5`. The other side of that same market is
  `outcome_key: "away", line: 3.5`. Home 104, away 100: the first wins (104 - 3.5 > 100), the
  second loses (100 + 3.5 < 104).
- Half-point lines cannot push. Whole-number lines push when the margin (spread) or the combined
  score (total) lands exactly on the number.
- Whether a moneyline is 3-way comes from the league (`has_draw`). `draw` is rejected for a 2-way
  market.
- Lines are compared as exact decimals, not binary floats.

A bet leg is **gradeable** when it has an `event_id`, a market of `moneyline`, `spread` or
`total`, an `outcome_key`, and a `line` for spread and total. Auto-settlement only settles a bet
when every leg is gradeable and every leg's event is final. For a multi-leg bet: any lost leg
loses the bet, pushed legs drop out, and if every leg pushed the bet is a push. A multi-leg bet
that carries its own price (typical for same-game parlays) is settled automatically only when
every leg won, a leg lost, or every leg pushed; a mix of wins and pushes needs the book's reduced
price, so it is left for the user (`manual_result_required`).

Limitations: only full-game moneyline, spread and total are graded. Player props, futures,
alternate periods, half-point results (`half_won`, `half_lost`), voids and cash-outs are not
derived from scores and stay manual. The synthetic provider has no overtime or shoot-out rule
variants; a real provider would need a per-league statement of which score a market settles on.

Limitation: sportsbook house rules differ (dead heats, reduced-juice pushes, parlay
reductions). OddVex records what the user or the import source reports and applies the
standard rules above; the sportsbook's own settlement is authoritative.

## Best price against the consensus of the other books (value screen)

`quant.value.best_price_vs_consensus`, used by `GET /v1/value`.

For one outcome of one market, take the comparable quotes: books that are open, not stale and
on the same line (for spread and total every line is its own group; a longer price on another
line is a different bet, not a discrepancy).

1. **Best book** `b*`: the highest decimal price for the outcome. The first book wins a tie.
2. **Consensus without the best book**: the mean, over every *other* book `b`, of that book's
   multiplicative no-vig probability of the outcome,
   `p = (1 / (n - 1)) * sum_{b != b*} fair_b(outcome)`.
   The best book is left out because its own long price lowers its own fair probability, so
   including it would pull the consensus towards the price being tested.
3. At least **2 other books** are required. With fewer, nothing is reported for the outcome.
4. **Edge** = `quant.ev.expected_value(p, best price).ev_per_unit = p * decimal - 1`, the
   expected profit per 1 unit staked *if `p` were the true probability*.
   `breakeven_probability = 1 / decimal`.

Worked example, outcome 1 of a two-way market:

| Book | Outcome 1 | Outcome 2 | No-vig probability of outcome 1 |
| --- | --- | --- | --- |
| A | 2.10 | 1.80 | 6/13 = 0.461538 (not used: A has the best price) |
| B | 2.00 | 1.90 | 19/39 = 0.487179 |
| C | 1.95 | 1.95 | 1/2 = 0.500000 |

Consensus = (19/39 + 1/2) / 2 = 77/156 = 0.493590. Edge = 77/156 x 2.10 - 1 = 0.036538.
Breakeven = 1 / 2.10 = 0.476190. With A included the consensus would have been
113/234 = 0.482906.

Limitations, which the API states in `caveat`: a price above the consensus is **not proof of
an edge**. The consensus is an average of a few books and can be wrong; the best book may
simply be the slow or the sharp one; limits and availability differ by sportsbook; prices
move. It compares prices and is not a prediction. On the synthetic data every book is the
same model plus a margin and noise, so no row reflects a real edge.

## Consensus stress test (F09)

`quant.value.consensus_stress`, the method `value.consensus_stress@1`, used by
`GET /v1/value?stress=true` behind the `consensus_stress` flag.

For one value row (one outcome's comparable group: the best book and its `n - 1` consensus
books), every book `b` of the group is removed in turn, the best book included, and the
comparison is made again exactly as the value screen would make it without `b`:
`without(b) = best_price_vs_consensus(group minus b)`. Removing a consensus book keeps the
best price and averages the other consensus books; removing the best book compares the
next-best price (the first book at the highest remaining price) with the consensus of the
books left. With fewer than 2 other books left there is no comparison (null values).

Two thresholds, both module constants in `quant/value.py`; changing either one needs
version 2 of the method (its pinned vectors and digest refuse the change otherwise):

```
STRESS_THIN_BELOW_BOOKS = 4
LISTED_EDGE_ABOVE = 0.0
```

- **Thin coverage**: fewer than `STRESS_THIN_BELOW_BOOKS` books feed the consensus.
- **Erases**: without `b`, no comparison remains, or its unrounded edge is at or below
  `LISTED_EDGE_ABOVE`. That constant is also the value screen's own listing rule: an outcome
  is listed when its unrounded edge is above it. Both decisions go through one predicate,
  `quant.value.is_listed`, so "erases" means exactly "the screen would not list it". It is
  measured against 0, not against a user's minimum-edge filter.
- **Fragile** = thin coverage, or at least one removal erases.

Each book's age is whole seconds between its quote's own timestamp and the clock, floored; a
timestamp up to 60 s ahead of the clock counts as 0 s old. Each book's no-vig probability is
its own multiplicative no-vig probability of the outcome. Probabilities and edges are rounded
to 6 places like the rest of the value screen.

Worked example (the `DRIVER` fixture, home side): northline +150 (2.50) is the best price;
the consensus of cardinal +145/-185, summit +140/-180, kestrel +142/-182 and blueharbor
+100/-120 is 0.411978 and the edge 0.029945. blueharbor's no-vig home probability is
0.5 / (0.5 + 0.545455) = 0.478261. Without it the consensus is (0.386048 + 0.393258 +
0.390344) / 3 = 0.389883 and the edge 0.389883 x 2.5 - 1 = -0.025291: that one removal
erases the comparison, so the row is fragile. Without northline, cardinal's 2.45 against the
mean of the other three (0.420621) still has an edge of 0.030522.

The calculation runs in linear time (about `3n` no-vig calls per row); a property test checks
that every field equals the direct definition bit for bit. A sturdy comparison is still not a
prediction.

## Tracker analytics

`quant.tracker` (pure helpers) and `bets.analytics` (grouping), used by
`GET /v1/bets/analytics`. Settled bets only. Money sums, ROI and CLV are the same functions the
summary uses.

- **Odds band**: by the bet's price as a whole-number American price (even money is +100):
  -200 or shorter; -199 to -110; -109 to +100; +101 to +200; longer than +200. A parlay is
  banded by its combined price.
- **Win rate** = wins / (wins + losses), where a win is a settled bet with positive profit
  and a loss one with negative profit. Pushes and voids (zero profit) are in neither.
- **Staked** excludes void bets, as in the summary. **Average stake** and **average odds**
  (arithmetic mean of decimal odds, not stake-weighted) also leave void bets out.
- **Weekday** is the UTC weekday the bet was placed; **month** is the UTC month it was
  settled, matching the summary's timeline.
- **Streaks**: bets in settlement order. A zero-profit bet neither extends nor ends a run.
  `current_streak` is the run the most recent decided bet belongs to.
- **CLV**: bets with a closing price on every leg. `share_beating_close` is the share with CLV
  above 0. Buckets are below -5%, -5% to -2%, -2% to 0%, 0% to 2%, 2% to 5%, 5% or more; a
  bucket includes its lower bound.
- **Stake distribution**: under 10, 10 to 24.99, 25 to 49.99, 50 to 99.99, 100 or more.

Limitation: these describe a history; they do not estimate skill or future results. With
fewer than 30 settled bets the API says so in `sample_note`: a win rate or ROI from a sample
that small is mostly noise, and even a few hundred bets leave wide uncertainty.

## Dollar View: a price per $100 (F06)

For a price with exact decimal odds `d` and a fair probability `p`:

| Amount | Formula |
| --- | --- |
| Won (profit on $100 if it wins) | `100 x (d - 1)` |
| Fair won (profit on $100 at the fair price) | `100 x (1/p - 1)` |
| Expected cost per $100 | `100 x (1 - p x d)`; negative when the price pays more than fair |

- Exact arithmetic: `d` is a fraction (`1 + A/100` or `1 + 100/|A|` for an American price
  `A`, an entered decimal or fraction digit for digit, a stored tracker price as stored) and
  `p` is the exact value of the fair probability the screen works with, never a figure
  rounded for print and then used again. On the calculators that is the unrounded value: the
  no-vig calculator's fair price is restated from the decimal it is built from
  (`probability_to_decimal` of the unrounded no-vig probability, so `p` = 1 / that decimal),
  the CLV calculator's no-vig closing probability unrounded, a parlay's combined probability
  as the exact product of the probabilities entered for its counted legs, an entered
  probability as typed. On the board screens the consensus estimate is defined at 6 places by
  its method and shown, and no other fair price is shown, so it is used as printed
  (`Fraction(repr(p))`). `fair_probability` is always the printed figure. Each amount is
  rounded once, half up (a tie away from zero), to the cent; `-0.00` is written `0.0`. So
  -150 against 0.59997 costs exactly 0.005, shown 0.01, and against 0.30003 exactly 49.995,
  shown 50.00. Four parlay legs at +400 and 0.15 cost exactly 68.359375 against
  0.15^4 = 0.00050625, shown 68.36 (the printed 0.000506 would give 68.38), and the no-vig
  calculator's fair price of +88736/-100000 is +88747, decimal 888.4725: its dollars are
  88747.25 (the printed 0.001126 would give 88709.95).
- The fair price is a consensus estimate (the mean no-vig probability of the compared
  sportsbooks, at least 2: the quoted book itself is one of them on the odds screen, the
  other books on the value screen), or the no-vig probability of the prices entered, or the
  win probability entered. It is never a prediction.
- No cost is given (`cannot_price`) for a consensus of fewer than 2 books
  (`thin_consensus`), a quote outside the comparison (`not_compared`: stale, suspended or off
  the consensus line), a price with no fair price (`no_fair_price`), a tracker bet
  (`not_kept`: Dollar View does not compare a tracked bet with a placement-time consensus;
  the snapshot archive's as-of read could give one for a structured leg captured while
  `snapshot_archive` was on, see OQ-75), a fair probability that is 0 or 1 or
  whose fair price 1/p is longer than decimal 9999999999.999999 (`probability_out_of_range`:
  a consensus printed as 0 or 1, or a win probability under about 1e-10 typed into a
  calculator, alone or as a parlay's product) and a price not above even or longer than
  that bound (`price_out_of_range`). The bound is the one every calculator price already has
  (`odds.MAX_DECIMAL_ODDS`); inside it every amount is a finite number of at most about
  10^12 dollars. A calculator's fair probability inside the bound is priced from its exact
  value: a 10-leg parlay at 0.2 a leg, whose combined probability prints as 0.0, costs
  exactly 0.00 (0.2^10 x 5^10 = 1). The functions never raise for a value they are given.
- A prop consensus is new: the mean multiplicative no-vig over and under probability, 6
  places, of the open, non-stale offers on the consensus line that price both sides.

## Registered methods (calculation provenance)

Every number the odds, value, prop, tracker and calculator routes show is the output of one
of these named, versioned methods (`provenance/methods.py`, functions in `quant/`). With
`provenance=true` a response names the method and version behind each number, with its
exact inputs and as-of time (`docs/features/p0-2.md`). A changed calculation is a new
version: each version is pinned by its test vectors and digests in
`tests/provenance_data/`. Stored methods write a bet's columns; no version of them is ever
removed.

| Method | Inputs | Stored | What it computes |
| --- | --- | --- | --- |
| `archive.placement_prices@1` | legs, book_ids, sportsbooks | no | Per leg of a bet, from the archive rows read at its placement time: the best open, non-stale, fully priced price overall and at your books (filtered by provider sportsbook id, labelled by key; for spread and total only books quoting the leg's line), or why it cannot be priced (F03). |
| `calc.clv@1` | request | no | The price taken over the closing price, less 1; with the other side's closing price, the no-vig closing probability, its difference from the implied probability of the price taken and the EV at the close. |
| `calc.convert@1` | request | no | The price typed in American, decimal or fractional odds, in the four notations. |
| `calc.ev@1` | request | no | Expected profit per unit and for the stake at the price, for the win probability the user entered, with the break-even probability and the difference between the two. |
| `calc.no_vig@1` | request | no | Each outcome's implied probability divided by their sum (multiplicative no-vig), its fair price, the overround and the hold, rounded to 6 places. |
| `calc.parlay@1` | request | no | The product of the counted legs' prices (pushed and void legs drop out), payout and profit for the stake, and the product of the legs' probabilities when every active leg has one and the legs are from distinct known events. |
| `check.leg@1` | quotes, clock, books | no | One bet slip leg (F01) against the open, non-stale books quoting its exact line: the mean multiplicative no-vig probability of the outcome over at least 3 books, rounded to 6 places, and its price; the best price overall and at the user's books (the first book in provider order wins a tie); and the cost of the offered price per $100, 100 x (1 - offered decimal x that probability), to the cent. Not priced, with the reason, below 3 books or when the line is not offered. |
| `check.slip@1` | legs, clock | no | A parlay (F01) of legs in different games: the product of the legs' fair probabilities, rounded to 6 places, and its price; its sample size (`min_books_used`, the fewest books behind any leg's fair probability) and its time (`as_of`, the oldest of the legs' times: a leg's archive capture time `captured_at` when it was priced from the snapshot archive, else the instant it is priced at); the offered price (the slip's total, or the product of the legs' prices); and the cost per $100 as for a leg. Not priced when two legs may share a game or a leg is not priced, or when the legs read are not the slip it states (`legs_differ`: a header states another leg count, or one leg read on a slip that says it is a parlay: a total line with a parlay word, or a header with a parlay word or a count of 2 or more; the parser decides this and passes it in as `parlay_stated`). |
| `check.unpriced_leg@1` | (none) | no | A bet slip leg (F01) that is not priced: its offered price in four notations and its selection as read; every other output is null. |
| `dollars.best_moneyline@1` | event, quotes, clock | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for each side's best moneyline price against the moneyline consensus of the same quotes (at least 2 books); null for a final event. |
| `dollars.bet_legs@1` | bet | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for each leg's price and closing price as entered; no cost: Dollar View does not compare a tracked bet with a placement-time consensus (OQ-75). |
| `dollars.bet_price@1` | price | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for a bet's shown price; no cost: Dollar View does not compare a tracked bet with a placement-time consensus (OQ-75). |
| `dollars.book_rows@1` | quotes, clock | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for every quoted price, each consensus fair price and each best price against the consensus of the compared books (at least 2); a quote outside the comparison is not compared. |
| `dollars.calc_clv@1` | request | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for the price taken and the closing price against the unrounded no-vig closing probability. |
| `dollars.calc_convert@1` | request | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for the price typed; there is no fair price to compare. |
| `dollars.calc_ev@1` | request | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for the price typed against the win probability entered. |
| `dollars.calc_no_vig@1` | request | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for each fair price shown, from the exact decimal it is built from (p = 1/that decimal), and for each price typed against it. |
| `dollars.calc_parlay@1` | request | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for each leg against its entered win probability and for the exact product of the counted legs against the exact product of their entered probabilities. |
| `dollars.prop_offers@1` | offers, clock | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for each prop over and under and the best of each against the mean no-vig probability, 6 places, of the compared offers pricing both sides (at least 2). |
| `dollars.value_row@1` | quotes, clock | no | Per $100 risked: won = 100 x (d - 1), fair_won = 100 x (1/p - 1), cost = 100 x (1 - p x d), exact arithmetic rounded once half up to the cent, for a value row's best price against its consensus of the other books. |
| `event.score@1` | event | no | The provider's score of the event, shown as given; null for both sides before it starts. |
| `history.points@1` | series | no | Each recorded price and line of each book and outcome, shown as given. |
| `leak.week@1` | bets, book_ids, sportsbooks | no | One week of the Leak Report (F03): per single bet the dollars paid above the best price at your books at placement, stake x (1 - price / best), floored at 0 and rounded half up to the cent (counted at or above the best price when price >= best, before the dollars are rounded), and the CLV against the best price at your books at the last pregame capture (6 places; +0, never -0); every archive price compared with the bet's (best at placement, best close) is first taken to the bet's recorded precision, 6 places half up, so a bet entered at exactly the best price is at it; results by bet type; each rate a ratio estimate with a 95% delta-method interval from 10 bets, clamped to its range. |
| `odds.best_moneyline@1` | event, quotes, clock | no | Highest moneyline price per side among open, non-stale books quoting every side; the first book in provider order wins a tie; null for a final event. |
| `odds.best_prices@1` | quotes, clock | no | Highest price per outcome among open, non-stale books on the consensus line; the first book in provider order wins a tie. |
| `odds.book_rows@1` | quotes, clock | no | Each book's quote as given, with its staleness and whether each price is the best among open, non-stale books on the consensus line. |
| `odds.consensus_line@1` | quotes, clock | no | Most common line among open, non-stale books; a tie goes to the line nearest the median, then the lower one; null for moneyline. |
| `odds.consensus_probability@1` | quotes, clock | no | Mean of each compared book's multiplicative no-vig probability per outcome, rounded to 6 places, over open, non-stale books on the consensus line. |
| `odds.hold@1` | quotes | no | Each priced book's hold, 1 - 1/sum(implied probabilities), rounded to 6 places. |
| `odds.stale_after@1` | clock | no | The stale threshold for the event's status: a configured setting, shown as given. |
| `onboarding.unit_size@1` | stakes | no | The unit size proposed by Import-First Setup (F14): the median of the stakes of the user's bets counted (at most the 100 most recent, or one slip's stake), the mean of the two middle stakes when the count is even, exactly, then rounded to the cent half up; null with the reason `no_stakes` when no stake is counted and `out_of_range` below 0.01 or above 1,000,000 (P0.4's unit size bounds, constants of version 1), whatever the number of digits (a median more than a dollar above the ceiling is out of range before it is rounded). A proposal for the user to confirm, not a limit or a recommendation. |
| `prop.averages@1` | log | no | Means of the stat, rounded to 2 places, over the selected games, the season, home games, away games and games against the next opponent. |
| `prop.best_prices@1` | offers, clock | no | Highest over and under price among open, non-stale offers on the consensus line; the first book in provider order wins a tie. |
| `prop.board_hit_rate@1` | offers, clock, recent_values | no | Share of the player's last 10 listed games above the consensus line, pushes excluded, rounded to 4 places; null with no consensus line. |
| `prop.consensus_line@1` | offers, clock | no | Most common line among open, non-stale prop offers; a tie goes to the line nearest the median, then the lower one. |
| `prop.game_log@1` | log | no | The player's games in the chosen split, cut to the most recent window, with the stat value as given. |
| `prop.grading_line@1` | offers, clock, log | no | The consensus line; without one, the season median truncated to a whole number plus 0.5. |
| `prop.hit_rate@1` | offers, clock, log | no | Share of the selected games above the grading line, pushes excluded, with a 95% Wilson interval (z = 1.96), rounded to 4 places. |
| `prop.offer_rows@1` | offers, clock | no | Each book's prop offer as given, with its staleness and whether its over and under are the best among open, non-stale offers on the consensus line. |
| `prop.trend_stress@1` | offers, clock, trend_log | no | The hit rate of the selected games beside every logged game in the same split, the graded games they share, both rates with any one game of the baseline dropped (recent or older) and without games past regulation, and a verdict from the two flags; a change is material at 10 percentage points, when no recent game remains, or when the recent rate no longer sits on the same side of the baseline. |
| `scorecard.series_summary@1` | facts | no | Counts of a series' records and games (F12); the mean edge at the flag and mean CLV with 95% intervals from the larger of the independent and the game-clustered standard error; the share that beat the close and the observed win share per bin of predicted probability (edges 0, 0.2, 0.4, 0.6, 0.8, 1) with Wilson intervals at a design-effect-adjusted size; each withheld below 30 records or 30 games; rounded to 6 places. |
| `scorecard.value_flag@1` | flag | yes | One value flag of the open scorecards (F12): `value.best_vs_consensus@1` at the archive capture that first flagged it; the mean no-vig probability of the outcome over every usable book on the same line at the closing capture (at least 2) and CLV, the exact decimal price times that probability less 1, rounded to 6 places; and the result, graded on the outcome's own line against the final score. |
| `tracker.analytics@1` | facts | no | Groups of settled bets by odds band, UTC weekday placed and UTC month settled, streaks in settlement order, average stake and odds, CLV and stake buckets. |
| `tracker.bet_clv@1` | bet | no | Closing line value of the whole bet: the product of the leg prices over the product of their closing prices, less 1, rounded to 6 places; null unless every leg has a closing price. |
| `tracker.entered@1` | bet | no | The stake, leg lines and leg prices as entered by the user or the sync provider, each price shown in four notations. |
| `tracker.imported_settlement@1` | settlement | yes | The sync provider's result and amount returned, the amount rounded half up to the cent, and the profit as that amount less the stake. |
| `tracker.leg_clv@1` | bet | no | Closing line value of each leg: its price over its closing price, less 1, rounded to 6 places. |
| `tracker.parlay_price@1` | pricing | yes | The product of the leg prices, rounded half up to 6 decimal places, as stored. |
| `tracker.potential@1` | bet, price | no | Stake times price, and that less the stake, rounded half up to the cent; 0 when the stake is not above 0. |
| `tracker.settle_parlay@1` | settlement | yes | Result, payout and profit of a parlay priced from its legs: pushed and void legs drop out, the payout is the stake times the unrounded product of the counted legs, rounded half up to the cent. |
| `tracker.settle_single@1` | settlement | yes | Payout and profit of a bet at its own price for its result (half results pay half the stake at the price; a cash-out returns its amount), rounded half up to the cent. |
| `tracker.shown_money@1` | payout, profit | no | The stored payout and profit, shown as numbers. |
| `tracker.shown_price@1` | price | no | The bet's price in four notations and as decimal odds to 4 places. |
| `tracker.summary@1` | facts | no | Totals and breakdowns over settled bets (void bets out of staked), the mean CLV of every bet with one, and cumulative profit by UTC settlement date. |
| `tracker.tag_results@1` | lines, tags | no | Per tag, over its settled bets that are not void and have an amount (counted): ROI as profit over staked, rounded to 6 places, with a 95% normal interval of the ratio estimator (z = 1.96, low end floored at -1, null when every bet returned the same share of its stake: every residual is 0, decided in exact integer arithmetic without dividing, so a share such as 1/3 counts too); and the mean CLV of its settled bets with one, rounded to 6 places. Both need 30 bets, otherwise they are null with status not_enough_data. |
| `tracker.unsettled@1` | bet | no | No payout or profit is recorded for the bet: it is pending, or it was imported settled without an amount. |
| `value.best_vs_consensus@1` | quotes, clock | no | The best open, non-stale price of an outcome against the mean no-vig probability of at least two other books on the same line, and its expected value per unit staked if that mean were the true probability. |
| `records.loss_estimate@1` | wagers, period, rules | no | The lesser of the rule's loss fraction times the tax year's losses, rounded half up to the cent, and its winnings, over the same bets as `records.tax_year`; nothing when no rule covers the year (F05, `tax_estimate` flag; an estimate, not tax advice). |
| `records.tax_year@1` | wagers, statements, period, clock | no | Winnings, losses and net of the settled bets whose settlement date (placement when there is none) in the chosen time zone falls in the tax year, by sportsbook and day, in exact cents (`Decimal`, never a float; an input with more than two places is refused); each statement-covered day compared with the tracker; and the runs of days no statement covers up to today (F05). |
| `value.consensus_stress@1` | quotes, clock | no | Every book in a value row's comparison, the best-priced book included: each quote's age and no-vig probability, and the best book, consensus and edge recomputed with that book removed; coverage is thin below 4 consensus books, and the comparison is fragile when thin or when one removal leaves no edge above 0. |

**Records (F05) and time zones.** A wager's local date comes from `zoneinfo`, which reads the
system's zone files first and the `tzdata` package second, so CI (Ubuntu's files) and the API
image (the `tzdata` wheel) can use different releases of the data. The curated vectors and the
seeded sampler of `records.tax_year@1` therefore use only the eight time zones a report offers
and dates from 2008 on, where every release agrees; a tzdata release cannot move the pinned
digest. Every amount is exact cents: a sum of ten profits of 0.10 and 0.20 is `1.50`.
