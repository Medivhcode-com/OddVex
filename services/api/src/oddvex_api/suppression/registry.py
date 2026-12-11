"""What the suppression hook covers, and what it leaves alone with the reason why.

The tests read these maps; they do not trust them:

* a walker over the published OpenAPI document finds every operation whose answer can
  hold a price, and each one must be in :data:`SURFACES` or in
  :data:`EXEMPT_OPERATIONS` (with a reason);
* every operation in :data:`SURFACES` must depend on the viewer dependency
  (``deps.get_viewer``), which is where the hook is called and the header is set, and is
  called as a suppressed and as an unsuppressed user;
* every assistant intent must be in exactly one of :data:`MARKET_INTENTS` and
  :data:`OTHER_INTENTS`, and every alert rule kind in exactly one of
  :data:`MARKET_RULE_KINDS` and :data:`OTHER_RULE_KINDS`;
* every card kind of the Today screen (F04) must be in exactly one of
  :data:`MARKET_CARD_KINDS` and :data:`OTHER_CARD_KINDS`, and the screen's rule gate
  refuses to run a rule whose kind is in neither;
* every class with a ``deliver`` or ``send`` method must subclass a hooked base or be in
  :data:`NOT_A_CHANNEL`.

A map is the place a person decides; the walkers make sure nobody forgets to.
"""

from __future__ import annotations

from typing import NamedTuple


class Surface(NamedTuple):
    #: Published as ``x-oddvex-surface`` on the operation; the clients match on it.
    key: str
    #: What a suppressed viewer gets (always with the ``X-OddVex-Suppressed`` header).
    suppressed_answer: str


_SCHEDULE = "The schedule, scores and players as usual; every `best_moneyline` is null."
_REFUSED = "409 `suppressed`, before any current price or line is read."

#: Opportunity surfaces: operation id -> surface. The viewer dependency resolves the
#: verdict only for these operations; everywhere else it answers "not suppressed"
#: without a query.
SURFACES: dict[str, Surface] = {
    "list_events": Surface("schedule", _SCHEDULE),
    "get_event": Surface("schedule", _SCHEDULE),
    "get_player": Surface("schedule", _SCHEDULE),
    "get_event_odds": Surface(
        "odds", "The event as usual; no books, no consensus, no holds, no best prices."
    ),
    "get_event_line_history": Surface("line_history", "No series."),
    "get_player_props": Surface(
        "prop_research",
        "No offers and no consensus line; the hit rate, the game log and the trend stress "
        "test are graded on the season median line (`line_source: season_median`).",
    ),
    "list_props": Surface("prop_board", "An empty list."),
    "list_value": Surface("value_board", "No rows; the method and caveat as usual."),
    "list_watchlist": Surface("watchlist", "Your items as usual; event prices are null."),
    "add_watchlist_item": Surface("watchlist", "Your item as usual; event prices are null."),
    "list_watchlist_events": Surface("watchlist", "Your events as usual; prices are null."),
    "list_alerts": Surface(
        "alerts", "Your rules as usual (your own threshold and baseline); event prices null."
    ),
    "create_alert": Surface(
        "alerts",
        "Price, game-start and game-final rules are created as usual, event prices null. "
        "A line-move rule takes the current consensus line as its baseline: " + _REFUSED,
    ),
    "update_alert": Surface(
        "alerts",
        "Pausing and resuming as usual. Re-arming a line-move rule takes the current "
        "consensus line as its new baseline: " + _REFUSED,
    ),
    "get_feed": Surface(
        "community_picks", "Without other members' pending picks (tips on games not yet final)."
    ),
    "list_picks": Surface(
        "community_picks",
        "Without other members' pending picks. Your own picks and graded picks as usual.",
    ),
    "get_pick": Surface(
        "community_picks", "404 for another member's pending pick; anything else as usual."
    ),
    "create_pick": Surface(
        "community_picks", "The server prices a pick at the best current price: " + _REFUSED
    ),
    "assistant_query": Surface(
        "assistant",
        "Market questions (odds, line movement, player trends) get a fixed paused reply "
        "with no data; every other reply as usual.",
    ),
    "check_bet_slip": Surface(
        "check_my_bet",
        "409 `suppressed`, before the slip is read, parsed or counted. Logging a bet "
        "through the tracker stays available.",
    ),
    "get_leak_report": Surface(
        "leak_report",
        "A fixed paused body: the week fields, `suppressed: true`, a note, and every "
        "figure section null. No bet or archive row is read (F03).",
    ),
    "get_leak_report_breakdown": Surface(
        "leak_report",
        "A fixed paused body: the week fields, `suppressed: true`, a note, and the "
        "tables null. No bet or archive row is read (F03).",
    ),
    "get_today": Surface(
        "today",
        "Your settlement, open-bet and staking-reminder cards as usual; watched games "
        "without prices; no alert or research cards, and they are not counted.",
    ),
    "explain_number": Surface(
        "explain",
        "Explanations of your own records and of calculator answers as usual; an "
        "explanation whose inputs hold current market data (book quotes, prop offers, line "
        "history) answers 409 `suppressed`.",
    ),
    "get_scorecard_series": Surface(
        "scorecard",
        "The series, method, scoring text, limits and abstentions as usual; `summary` is null.",
    ),
    "list_scorecard_records": Surface("scorecard", "An empty list; `next_before` is null."),
}

_OWN_RECORDS = (
    "The user's own records: every price in the answer is one the user recorded when "
    "they logged the bet, not a current market price. F11: records stay reachable."
)
_CALCULATOR = "A calculator: every price in the answer is one the caller sent."
_GRADED = (
    "Graded picks only: past results and the average price of settled picks; no open "
    "pick and no current price."
)

#: Operations whose answer can hold a price or a field named like market content
#: (``walkers.MARKET_FIELD``) but that are not opportunity surfaces.
EXEMPT_OPERATIONS: dict[str, str] = {
    "list_bets": _OWN_RECORDS,
    "create_bet": _OWN_RECORDS,
    "get_bet": _OWN_RECORDS,
    "update_bet": _OWN_RECORDS,
    "settle_bet": _OWN_RECORDS,
    "auto_settle_bets": _OWN_RECORDS,
    "get_bet_analytics": _OWN_RECORDS,
    "explain_bet_figure": _OWN_RECORDS,
    "get_bet_placement_prices": (
        "The archive's record of the best price when the user placed their own bet: a "
        "past price joined to the user's own record (P0.1)."
    ),
    "get_archived_event_odds": (
        "As-of query of the P0.1 snapshot archive, behind `snapshot_archive` (off), with "
        "no client screen. P0.1's files are not changed by P0.6; an as-of time close to "
        "now shows quotes that may still be current, so hooking it is OQ-47."
    ),
    "get_archived_player_props": (
        "As-of query of the P0.1 snapshot archive, behind `snapshot_archive` (off), with "
        "no client screen. Not changed by P0.6; see OQ-47."
    ),
    "get_archive_stats": (
        "Administrators only: the snapshot archive's size and row counts (`odds` is the "
        "number of stored rows, not a price); no market content (P0.1)."
    ),
    "export_my_data": "Data rights: the user's own export, everything stored about them.",
    "admin_export_user": "Data rights: an administrator exports an account on its owner's behalf.",
    "quant_convert": _CALCULATOR,
    "quant_no_vig": _CALCULATOR,
    "quant_ev": _CALCULATOR,
    "quant_parlay": _CALCULATOR,
    "quant_clv": _CALCULATOR,
    "get_leaderboard": _GRADED,
    "get_profile": _GRADED,
    "get_my_profile": _GRADED,
    "upsert_my_profile": _GRADED,
}

#: Assistant intents that answer with current market content: paused while suppressed.
MARKET_INTENTS: dict[str, str] = {
    "compare_odds": "Current prices of an upcoming game at every sportsbook.",
    "line_movement": "How a game's line has moved: current market content.",
    "player_trend": "A player's prop lines and offers next to the hit rate.",
}

#: Assistant intents that do not, each with the reason.
OTHER_INTENTS: dict[str, str] = {
    "explain_ev": "Explains a calculation on numbers the user typed.",
    "explain_no_vig": "Explains a calculation on numbers the user typed.",
    "bet_summary": "The user's own record (F11: records stay reachable).",
    "help": "Lists what the assistant can do; no data.",
    "fallback": "A fixed reply; no data.",
    "support": "Help resources: they must always reach the user.",
}

#: Alert rule kinds whose condition is a current market value. While the user is
#: suppressed the evaluator does not evaluate them at all (no state change, no
#: ``triggered_at``, no audit), so the alerts list, a surface, cannot show whether the
#: market crossed the rule; they fire on current data once the quiet ends, which is
#: current news, not stale news.
MARKET_RULE_KINDS: dict[str, str] = {
    "price_at_least": "Fires when the best current price reaches the user's threshold.",
    "line_move": "Fires when the current consensus line moves from the user's baseline.",
}

#: Alert rule kinds whose condition is the schedule or a result, not the market. While
#: the user is suppressed they are evaluated and used up without a notification (OQ-45):
#: delivered after the quiet, their news would be stale.
OTHER_RULE_KINDS: dict[str, str] = {
    "game_start": "The schedule: a game is about to start (stale once it has started).",
    "game_final": "A result: a game ended (stale once the quiet is over).",
}

#: Today card kinds (F04) that report or lead back to current market content. While the
#: viewer is suppressed the rule that makes them is not run at all: no query, no card and
#: no overflow count.
MARKET_CARD_KINDS: dict[str, str] = {
    "alert_reached": "Reports that a market crossed the user's price or line-move alert.",
    "last_research": "An invitation back into a game or player screen of prices and lines.",
}

#: Today card kinds that do not, each with the reason. Their rules run for a suppressed
#: viewer with the request's Board, which leaves the market out of every event.
OTHER_CARD_KINDS: dict[str, str] = {
    "settlement": "The user's own bets that need a result (F11: records stay reachable).",
    "open_bets": "A count of the user's own open bets.",
    "stake_reminder": "A responsible-gambling notice from the user's own records (OQ-65).",
    "watchlist_game": "The schedule: a followed game is live or starts soon; no prices.",
}

#: Emails that reach a suppressed user: the template name and the reason.
ACCOUNT_EMAILS: dict[str, str] = {
    "verify_email": (
        "An account control the user asked for in this session (confirm the address); "
        "F11 keeps account controls reachable."
    ),
    "password_reset": (
        "An account control the user asked for in this session (reset the password); "
        "F11 keeps account controls reachable."
    ),
}

#: ``module.Class`` names that have a ``deliver`` or ``send`` method but deliver nothing
#: to a user, with the reason. Empty today.
NOT_A_CHANNEL: dict[str, str] = {}
