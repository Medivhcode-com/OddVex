"""What the Quiet Mode routes answer (F11). Nothing here writes or reads a clock."""

from __future__ import annotations

from datetime import datetime

from ..db import ProfileSettings
from ..profile.reader import quiet_slots_in_effect, state_of
from .schemas import QuietModeOut


def quiet_mode_out(row: ProfileSettings | None, now: datetime) -> QuietModeOut:
    """Quiet Mode at ``now`` for a stored row (``None``: the user has no row).

    ``on``, ``source``, ``since`` and ``until`` are P0.4's ``state_of``, the same rule the
    suppression hook acts on; ``own_break`` and ``plan_break`` say which slots are in
    effect.
    """
    state = state_of(row, now)
    slots = quiet_slots_in_effect(row, now)
    return QuietModeOut(
        on=state.quiet,
        source=state.quiet_source,
        since=state.quiet_since,
        until=state.quiet_until,
        own_break="user" in slots,
        plan_break="plan" in slots,
    )
