"""The federal rule the loss estimate applies, as data (F05, ``tax_estimate`` flag).

**Not legal advice; not reviewed by counsel (OQ-70).** The build session read 26 U.S.C.
165(d) as amended by Public Law 119-21 (2025), section 70114: for tax years beginning
after 31 December 2025, deductible wagering losses are 90% of the losses, and no more
than the wagering gains. ``checked_on`` is the day the build session read it, not a date
counsel set. A new or changed rule is a new entry here and a new version of
``records.loss_estimate`` only if the arithmetic changes.
"""

from __future__ import annotations

from typing import Any

RULES: list[dict[str, Any]] = [
    {
        "first_tax_year": 2026,
        "last_tax_year": None,
        "loss_fraction": "0.90",
        "checked_on": "2026-12-03",
        "citation": "26 U.S.C. 165(d), as amended by Public Law 119-21 (2025), section 70114",
    }
]

LABEL = "Estimate, not tax advice"
EXPLANATION = (
    "For tax years from 2026, federal law limits deductible gambling losses to 90% of the "
    "losses and to no more than the gambling winnings. This applies that rule to the "
    "settled bets recorded here. It assumes you itemize deductions and that every "
    "recorded bet is a wager. It does not cover state tax. A tax professional decides "
    "what you can deduct."
)
NO_RULE_EXPLANATION = (
    "No rule is recorded here for this tax year, so no estimate is given. A tax "
    "professional decides what you can deduct."
)
