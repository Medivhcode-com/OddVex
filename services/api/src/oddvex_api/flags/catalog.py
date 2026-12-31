"""The known feature flags and their safe defaults.

A flag is a global on/off switch. The default lives here, in code (one flag,
``email_flows``, has a different default in production); an administrator can
override it with a row in ``feature_flags`` (``PUT /v1/admin/flags/{key}``). A key that
is not listed here does not exist, whatever the table holds.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..config import Settings


@dataclass(frozen=True, slots=True)
class FlagSpec:
    key: str
    default: bool
    description: str
    #: The default when ``ODDVEX_ENV=production``, where it differs from ``default``.
    default_in_production: bool | None = None
    #: Why the settings this feature needs cannot work together, or ``None``. While it
    #: names a problem the flag reads as off, whatever its default or stored state.
    settings_problem: Callable[[Settings], str | None] | None = None
    #: Other flags this feature needs. While any of them is off the flag reads as off,
    #: whatever its default or stored state (F07; F11 reuses it).
    requires: tuple[str, ...] = ()

    def default_for(self, production: bool) -> bool:
        if production and self.default_in_production is not None:
            return self.default_in_production
        return self.default


_SPECS = (
    FlagSpec(
        "community",
        False,
        "Community: profiles, structured picks, comments, follows, likes, reports and "
        "moderation. Off until user content and moderation are reviewed and approved.",
    ),
    FlagSpec(
        "community_leaderboard",
        False,
        "Community leaderboard (needs `community` too). Off until a responsible-gambling "
        "review approves leaderboards.",
    ),
    FlagSpec(
        "value_screen",
        True,
        "Market discrepancies screen: best price against the no-vig consensus of other books.",
    ),
    FlagSpec(
        "tracker_analytics",
        True,
        "Tracker analytics: odds bands, weekdays, months, streaks, CLV and stake sizes.",
    ),
    FlagSpec(
        "email_flows",
        True,
        "Email verification and password reset. Emails go to the outbox table; none is "
        "sent. On by default outside production and off in production, where no email "
        "provider is connected and a reset request would go nowhere.",
        default_in_production=False,
    ),
    FlagSpec(
        "premium_gating",
        False,
        "Enforce plan entitlements. While off, every feature is available to every plan. "
        "Turning it on is a pricing decision and needs Founder approval.",
    ),
    FlagSpec(
        "snapshot_archive",
        False,
        "Snapshot archive: capture book prices, event state and status records every few "
        "minutes and serve them as of a past time. Off by default; it uses disk on the "
        "shared server. Reads as off while the archive settings cannot work together "
        "(GET /v1/admin/archive/stats names the problem).",
        settings_problem=Settings.snapshot_settings_problem,
    ),
    FlagSpec(
        "calculation_provenance",
        False,
        "Calculation provenance: with `provenance=true` the odds, value, prop, tracker and "
        "calculator routes return the method, version, inputs and time behind each number; "
        "new bet prices and settlements store the method that produced them.",
    ),
    FlagSpec(
        "entitlement_keys",
        False,
        "Entitlement keys: Pro, a time-limited pass and organisation (b2b) keys, given by "
        "an administrator. Off by default; while off, access is decided by the plan alone. "
        "It sets no price: premium_gating still decides whether anything is enforced.",
    ),
    FlagSpec(
        "profile_settings",
        False,
        "Profile settings: state, sportsbooks held, odds format with implied probability, "
        "unit size and display mode, stored on the server and read by web and mobile. "
        "While off, both clients keep the odds format on the device.",
    ),
    FlagSpec(
        "data_feeds",
        False,
        "Additional data feeds (P0.5): lineups and news, live box scores, sportsbook house "
        "rules, state market catalogs, exchange contracts and fees, venue legal status by "
        "state. Synthetic fixtures only. While off, every feed answers unknown or empty.",
    ),
    FlagSpec(
        "suppression_hook",
        False,
        "Suppression hook: while on, a user in Quiet Mode (their own, or one a plan "
        "started) sees no current prices, lines or opportunity lists and is sent no "
        "notifications; alert rules are still evaluated but deliver nothing. Off: no "
        "effect.",
    ),
    FlagSpec(
        "check_my_bet",
        False,
        "Check My Bet: paste a bet slip to see each leg's fair price, the best price at "
        "your sportsbooks and the cost per $100; log it to your tracker. Off by default.",
    ),
    FlagSpec(
        "sync_inbox",
        False,
        "Sync and settlement inbox: which dates each sync account imported, gaps, likely "
        "duplicates and grading disagreements, with corrections to your OddVex record that "
        "you confirm and can undo. While off, imports record nothing extra.",
    ),
    FlagSpec(
        "leak_report",
        False,
        "Leak Report: a weekly report of what the user's own bets cost beyond the vig, "
        "from the snapshot archive: dollars paid above the best price at their books when "
        "placed, results by bet type and CLV against the best close, each with its sample "
        "and interval. Needs snapshot_archive. While off, both report routes answer 404.",
    ),
    FlagSpec(
        "today",
        False,
        "Today: a home screen of up to ten cards built by fixed rules from the user's own "
        "bets, staking reminder, watchlist and alerts (GET /v1/me/today). Off: the route "
        "answers 404 and web and mobile show the watchlist as before.",
    ),
    FlagSpec(
        "records_pack",
        False,
        "Records pack and tax center: tax-year winnings and losses by sportsbook and day, "
        "statement and CSV import, reconciliation, and a preparer packet. Off by default.",
    ),
    FlagSpec(
        "tax_estimate",
        False,
        "Adds an estimate of deductible gambling losses under the federal 90% rule to the "
        "records pack (needs `records_pack` too). Off until a lawyer has reviewed the "
        "wording (OQ-70).",
    ),
    FlagSpec(
        "dollar_view",
        False,
        "Dollar View (F06): a profile setting that restates every price on the odds, value, "
        "prop, tracker and calculator screens as dollars risked, dollars won and the "
        "expected cost per $100 against a consensus estimate. While off, the profile has "
        "no such setting and `dollar_view=true` is ignored.",
    ),
    FlagSpec(
        "tap_to_explain",
        False,
        "Tap to Explain: every number on the odds, value, prop and tracker screens and the "
        "calculators opens its method, formula, inputs, data time and source books; value "
        "rows and notifications get a 'why is this here' link. Needs "
        "`calculation_provenance`; reads as off while that flag is off.",
        requires=("calculation_provenance",),
    ),
    FlagSpec(
        "clear_mode",
        False,
        "Clear Mode (F08): the high-contrast display mode with labelled best and stale "
        "prices and throttled spoken updates, chosen in profile settings (needs "
        "profile_settings on). Free on every plan. While off, a stored Clear Mode reads "
        "as standard.",
    ),
    FlagSpec(
        "consensus_stress",
        False,
        "Consensus stress test on the value screen: with `stress=true` each row lists every "
        "book in its comparison, each quote's age and the comparison with each book removed, "
        "and says when the comparison is fragile. Off: the parameter is ignored.",
    ),
    FlagSpec(
        "trend_stress",
        False,
        "Trend stress test on prop research: with `trend_stress=true` the player props "
        "answer adds the recent hit rate beside every logged game, the games they share, and "
        "whether dropping one game or leaving out games past regulation changes the result. "
        "Off: the parameter is ignored.",
    ),
    FlagSpec(
        "quiet_mode",
        False,
        "Quiet Mode controls: a user starts and ends their own break on web and mobile, "
        "and sees a notice while it is on. Reads as off while suppression_hook is off. "
        "Switching it off does not end a break a user started; the user can still end it "
        "from Settings.",
        requires=("suppression_hook",),
    ),
    FlagSpec(
        "open_scorecards",
        False,
        "Open scorecards: public pages recording each value flag from the snapshot archive "
        "and how it compared with the closing line. Needs snapshot_archive to build new "
        "records.",
    ),
    FlagSpec(
        "market_search",
        False,
        "Plain-English market search: type a player or a team and a market to open that "
        "market's page. When a phrase fits more than one, it asks the user to choose; when "
        "OddVex does not carry the market, it says so. Shows no prices.",
    ),
    FlagSpec(
        "onboarding",
        False,
        "Import-first setup: after sign-up, connect a sportsbook account or paste one bet "
        "slip, review suggested settings and save the ones you choose. Needs "
        "profile_settings. Off by default.",
    ),
    FlagSpec(
        "bet_tags",
        False,
        "Bet tags: label your bets by hand or with rules, filter the tracker by tag, see "
        "results by tag, and export or import your bets as CSV with their tags. Off by "
        "default.",
    ),
)

KNOWN_FLAGS: dict[str, FlagSpec] = {spec.key: spec for spec in _SPECS}
