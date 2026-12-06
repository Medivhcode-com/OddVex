"""The sync provider's optional coverage (F02): what a provider says it fetched completely.

The inbox trusts a provider's ``coverage`` to mean "every bet the account had on these
dates is in this fetch", so the mock's coverage must hold every bet it returns and be a
valid range.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from oddvex_api.sync import FetchResult, MockSyncProvider


def test_mock_coverage_holds_every_returned_bet() -> None:
    provider = MockSyncProvider()
    now = datetime(2026, 3, 14, 19, 30, tzinfo=UTC)
    state = dict(provider.authorize({}, now).state)
    for _ in range(2):  # the first page, then the full history
        result = provider.fetch_bets(state, now)
        assert result.coverage is not None
        first, last = result.coverage
        assert type(first) is date and type(last) is date and first <= last
        placed = {bet.placed_at.astimezone(UTC).date() for bet in result.bets}
        assert min(placed) == first and max(placed) == last
        state = dict(result.state)


def test_coverage_is_optional_and_defaults_to_unknown() -> None:
    assert FetchResult(bets=(), state={}).coverage is None
