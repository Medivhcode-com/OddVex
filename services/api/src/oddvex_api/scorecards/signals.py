"""The signals an open scorecard scores, and the builder's own rules.

A series is identified by ``(signal, provider, signal version, scoring version, rules
version)``. The **rules version** covers every choice of the builder that decides which
records exist or what they hold: what counts as pregame, the closing rule and its 840 s
constant, the first-flag key, the capture and per-game caps and their order, and when a
game is ready. Any change to a rule constant below, or to builder code that changes the
records, needs a ``rules_version`` bump; the pinned builder digest
(``tests/scorecard_data/builder_digests.json``) fails CI otherwise. The pass limits
(``MAX_GAMES_PER_PASS``, the lookups, the back-off) change only *when* a game is scored,
not what is recorded for it, and need no bump.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FLAG = "open_scorecards"

#: First flags recorded per game; later ones are counted in ``over_cap``.
MAX_RECORDS_PER_GAME = 24
#: Pregame captures read per game (the latest ones); older ones are counted, not read.
MAX_CAPTURES_PER_GAME = 360
#: The longest interval between the last pregame capture and the first capture in
#: progress (or past the start) for the former to be the closing capture. Equal to P0.1's
#: default gap limit, and read from no setting, so a changed setting cannot change which
#: records get a CLV.
CLOSING_MAX_GAP_SECONDS = 840
#: Hours after a game's last capture after which it is scored without a final score.
FINAL_WAIT_HOURS = 72
#: The window of games considered by a pass: a game whose last capture is older is never
#: scored. Fixed, not tied to the archive's retention.
CANDIDATE_WINDOW_HOURS = FINAL_WAIT_HOURS + 24
#: Records and games a series holds at most; a full series takes no further game.
MAX_SERIES_RECORDS = 20_000
MAX_SERIES_GAMES = 100_000
#: Series one signal may have over all providers and versions.
MAX_SERIES = 6
#: The archive must keep a game's rows longer than the candidate window.
MIN_RETENTION_DAYS = 4

# Pass limits: when a game is scored, never what is recorded for it.
MAX_GAMES_PER_PASS = 1
MAX_FINAL_LOOKUPS_PER_PASS = 5
MAX_NO_LIVE_WRITES_PER_PASS = 20
#: The pass scores nothing while the archive's last two odds captures were further apart
#: than this share of P0.1's gap limit (``snapshot_max_gap_seconds``; 840 s by default, so
#: 420 s): two such intervals would pass P0.1's gap limit, so P0.1's documentation no longer
#: counts a missed capture as tolerated, and the builder stays out of the way. It builds
#: again in the turns after any shorter interval, such as the one that ends at the odds
#: capture P0.1 forces with the hourly props capture. P0.1 itself may record no gap.
BACKOFF_SHARE_OF_MAX_GAP = 0.5
#: When every odds capture of the last this many hours came more than the back-off limit
#: after the one before, no pass has built in that time (each one backed off), and the pass
#: exits ``BACKOFF_EXIT_CODE`` so the worker log says ``build_scorecards failed``. Three
#: hourly props captures fall in that window, each of which normally ends a short interval.
BACKOFF_ALERT_HOURS = 3
#: The odds runs of that window the alarm reads at most. Intervals over the limit fit at
#: most 26 times in three hours, so a window holding this many runs has short intervals and
#: raises no alarm.
BACKOFF_ALERT_MAX_RUNS = 200
BACKOFF_EXIT_CODE = 3
#: The worker turn, for the rotating start of the queue.
ROTATION_SECONDS = 120

MARKETS: tuple[str, ...] = ("moneyline", "spread", "total")


@dataclass(frozen=True)
class Signal:
    key: str
    name: str
    description: str
    signal_method: str
    scoring_method: str
    #: scoring version -> the signal method version it embeds.
    signal_version_of: dict[int, int]
    rules_version: int
    method_text: str
    scoring_text: str
    limits: tuple[str, ...] = field(default_factory=tuple)


VALUE_FLAGS = Signal(
    key="value_flags",
    name="Value flags",
    description=(
        "Each time the value screen's method found a sportsbook price above the no-vig "
        "consensus of the other books, and how that price compared with the closing line."
    ),
    signal_method="value.best_vs_consensus",
    scoring_method="scorecard.value_flag",
    signal_version_of={1: 1},
    rules_version=1,
    method_text=(
        "For each outcome of an upcoming event, the best open, non-stale price is compared "
        "with the mean no-vig probability of at least two other open, non-stale sportsbooks "
        "quoting the same line. The sportsbook with the best price is left out of that "
        "consensus. The edge is the expected value per 1 unit staked at the best price if "
        "the consensus probability were the true probability. A price is flagged when its "
        "edge is above zero."
    ),
    scoring_text=(
        "A value flag is recorded at the first snapshot archive capture that flagged the "
        "outcome at that line, among the game's last 360 captures before it started. The "
        "closing line is the mean no-vig probability of the outcome over every open, "
        "non-stale sportsbook on the same line at the last capture before the game was "
        "first seen in progress, when that capture was at most 14 minutes earlier. CLV is "
        "the flagged decimal price times that probability, less 1; a record beat the close "
        "when its CLV is above zero. The result is graded on the outcome's own line against "
        "the data provider's final score. Each game is scored once, after its final score "
        "or 72 hours after its last capture, and records are never changed afterwards."
    ),
    limits=(
        "OddVex checks for value flags at each capture of the snapshot archive, about every "
        "6 minutes, not continuously. A price that appeared and went between two captures "
        "is not recorded.",
        "The edge at the flag is the method's own estimate when it flagged the price; flags "
        "are chosen because it is above zero, so it is not a measured return.",
        "Records of one game share its final score and its closing line, so intervals are "
        "computed by game, and figures are withheld below 30 records or 30 games.",
        "Only games first captured after a series began are scored. A game that was never "
        "seen in progress, or that the data provider still lists as upcoming after 72 hours, "
        "is counted but not scored.",
        "Results come from the data provider's final score, not from a separate results source.",
        "A sportsbook's price may have had limits or may not have been available to every "
        "customer. These records describe prices; they are not predictions.",
    ),
)

SIGNALS: dict[str, Signal] = {VALUE_FLAGS.key: VALUE_FLAGS}
