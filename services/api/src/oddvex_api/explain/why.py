"""The "why is this here" rules (F07): reviewed static text per fixed rule.

Keys: ``value.row`` (a row of the value screen) and ``notification.<kind>`` (one per
notification kind). F04's Today cards add ``today.<kind>[.<reason>]`` here when F04 is
merged. A test requires a rule for every key and none for anything else. Each text was
checked against the code that applies the rule (``board.value_screen``,
``alerts/evaluator.py``, ``notifications/service.py``, the bet, sync and community routes);
where they differ, the words change, never the rule. Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WhyRule:
    version: int
    title: str
    summary: tuple[str, str]


_CARD = "Why this row is here"
_SENT = "Why you got this"
_SETTINGS = "You can turn this kind of notification off in Settings."

#: key -> rule. Returned sorted by key.
RULES: dict[str, WhyRule] = {
    "value.row": WhyRule(
        1,
        _CARD,
        (
            "The best open price for this outcome is longer than the average no-vig price of "
            "at least 2 other sportsbooks on the same line, by at least the minimum edge you "
            "chose.",
            "Rows are sorted by edge, largest first, and only games that have not started are "
            "listed. This compares prices; it is not a prediction.",
        ),
    ),
    "notification.price_alert": WhyRule(
        1,
        _SENT,
        (
            "You set a price alert on this selection. It is sent when the best open price "
            "reaches your number or better.",
            "An alert on one game is sent once; an alert on a team is sent once per game. You "
            "can pause or delete it on the Alerts screen.",
        ),
    ),
    "notification.line_move": WhyRule(
        1,
        _SENT,
        (
            "You set a line-move alert. It is sent when the consensus line moves from the line "
            "it started from by at least the amount you chose.",
            "You can pause, re-arm or delete it on the Alerts screen.",
        ),
    ),
    "notification.game_start": WhyRule(
        1,
        _SENT,
        (
            "You set a game-start alert. It is sent within the number of minutes before the "
            "start that you chose.",
            "You can pause or delete it on the Alerts screen.",
        ),
    ),
    "notification.game_final": WhyRule(
        1,
        _SENT,
        (
            "You set a game-final alert. It is sent when the data provider reports the game "
            "as finished.",
            "You can pause or delete it on the Alerts screen.",
        ),
    ),
    "notification.bet_settled": WhyRule(
        1,
        _SENT,
        (
            "Auto-settle graded one of your bets from the final score.",
            "You can check the result and change it on the Tracker screen. " + _SETTINGS,
        ),
    ),
    "notification.sync_finished": WhyRule(
        1,
        _SENT,
        (
            "An import from a connected sportsbook account finished or stopped.",
            "The Tracker screen lists what was imported. " + _SETTINGS,
        ),
    ),
    "notification.stake_reminder": WhyRule(
        1,
        _SENT,
        (
            "You set a weekly staking reminder. It is sent once a week, when the stakes of bets "
            "placed since Monday (UTC) reach your amount.",
            "Void bets are not counted. It is a reminder, not a limit; change or remove it in "
            "Settings.",
        ),
    ),
    "notification.new_follower": WhyRule(
        1,
        _SENT,
        (
            "Another member started following your community profile.",
            _SETTINGS,
        ),
    ),
    "notification.pick_comment": WhyRule(
        1,
        _SENT,
        (
            "Another member commented on one of your community picks.",
            _SETTINGS,
        ),
    ),
    "notification.pick_graded": WhyRule(
        1,
        _SENT,
        (
            "One of your community picks was graded from the final score.",
            _SETTINGS,
        ),
    ),
}
