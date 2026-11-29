"""Sportsbook house rules: how a book grades a bet when something unusual happens.

A row is a structured fact (topic and treatment), a short paraphrase and a citation. It
never holds the sportsbook's own text.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, Protocol, Self, runtime_checkable

from pydantic import model_validator

from .common import Day, FeedProvider, FeedRecord, Key, Paraphrase, StateCode

RuleTopic = Literal[
    "player_did_not_play",
    "player_left_early",
    "overtime",
    "postponement",
    "stat_correction",
    "regulation_time",
]
RuleTreatment = Literal["void", "action", "included", "excluded", "other"]
RuleVerification = Literal["verified", "unverified"]


class HouseRule(FeedRecord):
    """How one sportsbook treats one topic for one market of one league.

    - ``treatment``: ``void`` (stake returned), ``action`` (the bet stands), ``included``
      or ``excluded`` (overtime, extra time, a corrected stat), ``other`` (see ``detail``).
    - ``detail``: a paraphrase of at most 280 characters, never the book's wording.
    - ``state``: ``None`` when the source states the rule without naming a state. That is
      the book's general rule: a row for a state replaces it there, and it is not a
      statement that the rule holds in every state.
    - ``effective_from`` and ``effective_to``: in force from the first date up to, not
      including, the second. A rule may be published before it takes effect.
    - ``verification``: ``verified`` when the row was checked against the source's
      publication at ``as_of``; ``unverified`` when it is held but was not checked. A
      screen labels an unverified row.
    """

    rule_id: Key
    sportsbook_key: Key
    league: Key
    market: Key
    topic: RuleTopic
    treatment: RuleTreatment
    detail: Paraphrase | None = None
    state: StateCode | None = None
    effective_from: Day
    effective_to: Day | None = None
    verification: RuleVerification

    @model_validator(mode="after")
    def _dates_make_sense(self) -> Self:
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to is after effective_from")
        return self

    def in_force_on(self, day: date) -> bool:
        return self.effective_from <= day and (self.effective_to is None or day < self.effective_to)


@runtime_checkable
class HouseRulesProvider(FeedProvider, Protocol):
    """House rules by sportsbook, league and market."""

    def list_rules(
        self,
        sportsbook_key: str,
        league: str,
        market: str,
        state: str | None = None,
        on_date: date | None = None,
    ) -> list[HouseRule]:
        """The rules in force on ``on_date`` (default: the provider's date today), at
        most 50 and at most one per topic.

        ``state=None`` means no state was given: only the book's general rows are
        returned. With a state, a row for that state replaces the general row of the
        same topic. A value that is not a state code gives ``[]``.

        Unknown looks like ``[]``: no rule is held for the lookup. A missing topic is
        unknown, never "no special treatment".
        """
        ...
