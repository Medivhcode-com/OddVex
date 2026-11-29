"""P0.5 "Done when each has ... contract tests": every implementation of every feed
interface against the contract suite in ``feed_contracts.py``."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from oddvex_api.providers import ProviderHealth
from oddvex_api.providers.feeds import ExchangeContract, FeeSchedule, HouseRule, registry

from . import feed_contracts
from .feed_contracts import CHECKS, Check, Subject

SUBJECTS = feed_contracts.subjects()
CASES = [
    pytest.param(subject, check, id=f"{subject.kind}-{subject.label}-{check.__name__}")
    for subject in SUBJECTS
    for check in CHECKS[subject.kind]
]


@pytest.mark.parametrize(("subject", "check"), CASES)
def test_contract(subject: Subject, check: Check) -> None:
    check(subject)


def test_every_kind_is_under_contract() -> None:
    kinds = {kind.name for kind in registry.FEED_KINDS}
    assert len(kinds) == 6
    # Each interface has a provider with data and one without under the suite ...
    assert {s.kind for s in SUBJECTS if s.has_data} == kinds
    assert {s.kind for s in SUBJECTS if not s.has_data} == kinds
    # ... and checks of its own beside the shared identity check.
    assert set(CHECKS) == kinds
    for kind, checks in CHECKS.items():
        own = [check for check in checks if check is not feed_contracts.check_identity]
        assert len(own) >= 3, kind
        assert len(set(checks)) == len(checks), kind
    # A check belongs to one kind (apart from the identity check).
    seen: dict[Check, str] = {}
    for kind, checks in CHECKS.items():
        for check in checks:
            if check is feed_contracts.check_identity:
                continue
            assert check not in seen, (check.__name__, kind, seen.get(check))
            seen[check] = kind


def test_every_check_function_of_the_suite_is_run() -> None:
    """A check written in the suite but left out of ``CHECKS`` would never run."""
    written = {
        name
        for name, value in vars(feed_contracts).items()
        if name.startswith("check_") and callable(value)
    }
    listed = {check.__name__ for checks in CHECKS.values() for check in checks}
    assert written == listed


def test_a_subject_with_data_cannot_pass_on_nothing() -> None:
    """The suite fails a provider that claims data and returns none: the provider that
    knows nothing, put under contract as if it had data, fails at least one check of
    every kind."""
    for subject in SUBJECTS:
        if subject.has_data:
            continue
        claimed = Subject(subject.kind, "claims-data", subject.provider, True, subject.samples)
        failed = []
        for check in CHECKS[subject.kind]:
            try:
                check(claimed)
            except AssertionError:
                failed.append(check.__name__)
        assert failed, subject.kind


# ------------------------------------------------------------- date basis
#: 23:30 on 14 March in New York (UTC-5 before the clocks change) is 04:30 UTC on the
#: 15th. Every feed dates its answers by the UTC date of its clock.
LATE_LOCAL = datetime(2026, 3, 14, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
UTC_DAY = date(2026, 3, 15)


class _LateClock:
    """A correct provider on a clock that is not in UTC, near midnight: the rule and the
    fee it has take effect on the UTC date of its clock, which is its local tomorrow."""

    name = "late"
    data_mode = "synthetic"

    def now(self) -> datetime:
        return LATE_LOCAL

    def health(self) -> ProviderHealth:
        return ProviderHealth(provider=self.name, data_mode=self.data_mode, status="ok")

    def _known(self, provider_id: str) -> dict[str, Any]:
        return {
            "provider": self.name,
            "provider_id": provider_id,
            "fetched_at": LATE_LOCAL,
            "source": "Test source (synthetic)",
            "as_of": LATE_LOCAL,
        }

    def list_rules(
        self,
        sportsbook_key: str,
        league: str,
        market: str,
        state: str | None = None,
        on_date: date | None = None,
    ) -> list[HouseRule]:
        if (on_date or UTC_DAY) < UTC_DAY:
            return []
        return [
            HouseRule(
                **self._known("late:rule"),
                rule_id="late:rule",
                sportsbook_key=sportsbook_key,
                league=league,
                market=market,
                topic="overtime",
                treatment="included",
                effective_from=UTC_DAY,
                verification="verified",
            )
        ]

    def _contract(self) -> ExchangeContract:
        return ExchangeContract(
            **self._known("late:contract"),
            contract_id="late:c",
            venue_key="late-venue",
            title="Home side wins",
            status="open",
            event_id="evt_late",
            market="moneyline",
            outcome_key="home",
            match="exact",
        )

    def list_contracts(self, event_id: str, venue_key: str | None = None) -> list[Any]:
        return [self._contract()] if event_id == "evt_late" else []

    def get_contract(self, contract_id: str) -> ExchangeContract | None:
        return self._contract() if contract_id == "late:c" else None

    def get_fee_schedule(self, contract_id: str, on_date: date | None = None) -> Any:
        if contract_id != "late:c" or (on_date or UTC_DAY) < UTC_DAY:
            return None
        return FeeSchedule(
            **self._known("late:fee"),
            venue_key="late-venue",
            formula="rate_of_price_times_complement",
            rate=Decimal("0.07"),
            rounding="up_to_cent_per_order",
            effective_from=UTC_DAY,
        )


def test_the_date_checks_use_the_utc_date_of_the_provider_clock() -> None:
    """A provider whose clock is not in UTC is judged by the UTC date, as the guard and
    the fixtures date their answers: correct near midnight, it passes."""
    guards = {kind.name: kind.guard for kind in registry.FEED_KINDS}
    late = _LateClock()
    rules = Subject("house_rules", "late", guards["house_rules"](late), True)
    feed_contracts.check_rule_one_row_per_topic_in_force_on_the_date(rules)
    assert rules.provider.list_rules("northline", "nba", "points")
    exchange = Subject(
        "exchange",
        "late",
        guards["exchange"](late),
        True,
        feed_contracts.Samples(contract_event="evt_late"),
    )
    feed_contracts.check_exchange_fee_schedules(exchange)
