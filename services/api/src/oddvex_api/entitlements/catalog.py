"""The one place that says what each tier includes.

**No price has been set.** Every feature below is included in every user tier with the
same limits except eight. ``check_my_bet.checks_per_day`` (F01): the free tier has a
daily cap of 5 checks (a placeholder, owner question OQ-50) and premium and pro have none.
The cap is enforced only while the ``premium_gating`` flag is on, and only by F01's route
(``entitlements/uses.py`` counts the uses). ``leak_report.breakdown`` and
``leak_report.history`` (F03): the breakdown is Premium and Pro, and the history is 2 weeks
on Free and 52 on Premium and Pro, placeholders under D-019 with O-17 open (OQ-60).
``today.live_refresh`` (F04): Premium and Pro only, under D-019 with O-17 open (OQ-68).
``records_pack`` (F05): Premium and Pro, or a one-time unlock (OQ-71).
``bet_tags``, ``bet_tags.rules`` and ``bet_tags.results`` (F15): the free tier holds 3
tags, and bulk rules and results by tag are Premium and Pro, placeholders under D-019
with O-17 open (OQ-120).
Turning the flag on is a pricing decision.
Deciding that a feature is premium-only, setting a price or activating billing are
Founder approval gates (PROJECT_CONSTITUTION.md, section 3). The premium-only entries
follow the Tier line of their backlog item (``docs/backlog/feature-backlog.md``), built
under the Founder's waiver of the gates for the build session (decision D-019; open
decision O-17); each is listed for the Founder in its feature document. There is no
purchase route: a plan can only be set by an administrator
(``PUT /v1/admin/users/{id}/plan``), and Pro, a pass, a one-time unlock or an
organisation's b2b key can only be given by an administrator (``POST /v1/admin/grants``,
behind the ``entitlement_keys`` flag).

How to add a feature (every backlog item with a Tier does this)::

    "leak_report.breakdown": Feature(
        free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)
    ),

All three user tiers must be stated: no tier is implied by another. ``b2b`` is what an
organisation with an active b2b key gets (nothing, unless stated). ``per_league=True``
means a pass for a league counts for that league. A limit is "larger is more generous";
a restriction where smaller is better (a delay) is written as an on/off feature. The
numbers live in this file and nowhere else. Nothing outside this package reads this
module: routes ask :mod:`.service`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..alerts.schemas import MAX_ACTIVE_ALERTS

#: The values ``users.plan`` can hold. Pro, a pass and b2b are grants, not plans.
Plan = Literal["free", "premium"]
PLANS: tuple[Plan, ...] = ("free", "premium")

#: The user tiers, in the order an upgrade is suggested (``service.required_plan``).
TIERS: tuple[str, ...] = ("free", "premium", "pro")
#: One-time unlock keys: an administrator-given grant that opens exactly the feature whose
#: ``unlocked_by`` names it, with the premium column (F05). No price, no purchase.
UNLOCK_KEYS: tuple[str, ...] = ("records_unlock",)
#: Every key the resolver knows. ``pass`` gives the premium column for one league.
KEYS: tuple[str, ...] = ("free", "premium", "pro", "pass", "b2b", *UNLOCK_KEYS)


@dataclass(frozen=True, slots=True)
class Entitlement:
    enabled: bool
    #: A numeric allowance where the feature has one (alerts, hours of history). ``None``
    #: means no numeric limit. A larger number is more generous.
    limit: int | None = None


NOT_INCLUDED = Entitlement(False)


@dataclass(frozen=True, slots=True, kw_only=True)
class Feature:
    """What each tier gets for one feature."""

    free: Entitlement
    premium: Entitlement
    pro: Entitlement
    #: What an organisation with an active b2b grant gets. Never given to a user.
    b2b: Entitlement = NOT_INCLUDED
    #: True: the feature is used for one league at a time, and a pass for that league
    #: gives the premium column there.
    per_league: bool = False
    #: The unlock key (one of :data:`UNLOCK_KEYS`) whose active grant gives this feature
    #: the premium column, or ``None``: no unlock opens it.
    unlocked_by: str | None = None

    def tier(self, name: str) -> Entitlement:
        """The column of one user tier; ``KeyError`` for anything else."""
        if name not in TIERS:
            raise KeyError(f"unknown tier {name!r}")
        return getattr(self, name)  # type: ignore[no-any-return]


def _same_for_everyone(entitlement: Entitlement) -> Feature:
    return Feature(free=entitlement, premium=entitlement, pro=entitlement)


#: feature key -> what each tier gets. Read through ``catalog.CATALOG`` at call time.
CATALOG: dict[str, Feature] = {
    "alerts.max_active": _same_for_everyone(Entitlement(True, MAX_ACTIVE_ALERTS)),
    "value_screen": _same_for_everyone(Entitlement(True)),
    "tracker_analytics": _same_for_everyone(Entitlement(True)),
    "odds_history_hours": _same_for_everyone(Entitlement(True, 48)),
    "check_my_bet.checks_per_day": Feature(
        free=Entitlement(True, 5), premium=Entitlement(True), pro=Entitlement(True)
    ),
    "sync_inbox": _same_for_everyone(Entitlement(True)),
    # F03 Leak Report. Premium-only entries rest on D-019 with O-17 open; tier and
    # numbers are placeholders (OQ-60). The history is a number of weeks, at most 52.
    "leak_report": _same_for_everyone(Entitlement(True)),
    "leak_report.breakdown": Feature(
        free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)
    ),
    "leak_report.history": Feature(
        free=Entitlement(True, 2), premium=Entitlement(True, 52), pro=Entitlement(True, 52)
    ),
    # Premium-only (F04, Tier "free, premium live refresh"): Today refreshes itself while
    # it is on screen. The screen and every card are free.
    "today.live_refresh": Feature(
        free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)
    ),
    # F05 records pack and tax center. Tier: premium, plus a one-time unlock.
    "records_pack": Feature(
        free=NOT_INCLUDED,
        premium=Entitlement(True),
        pro=Entitlement(True),
        unlocked_by="records_unlock",
    ),
    # F06 Dollar View. Tier: free (an honesty feature): every plan and every visitor.
    "dollar_view": _same_for_everyone(Entitlement(True)),
    "tap_to_explain": _same_for_everyone(Entitlement(True)),
    # F08 Clear Mode: an accessibility (safety) feature, so free on every plan.
    "clear_mode": _same_for_everyone(Entitlement(True)),
    "consensus_stress": _same_for_everyone(Entitlement(True)),
    "trend_stress": _same_for_everyone(Entitlement(True)),
    "scorecards": _same_for_everyone(Entitlement(True)),
    "market_search": _same_for_everyone(Entitlement(True)),
    # F14 Import-First Setup (Tier: free): the same for every user tier.
    "onboarding": _same_for_everyone(Entitlement(True)),
    # Bet tags (F15). The numbers are placeholders until the Founder decides (OQ-01, OQ-120):
    # the limit of ``bet_tags`` counts the account's tags.
    "bet_tags": Feature(
        free=Entitlement(True, 3), premium=Entitlement(True), pro=Entitlement(True)
    ),
    "bet_tags.rules": Feature(free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)),
    "bet_tags.results": Feature(
        free=NOT_INCLUDED, premium=Entitlement(True), pro=Entitlement(True)
    ),
}
