"""Bet tags (F15): bulk rules on newly synced bets. Called by ``sync/router.run_sync`` with
the bets a run added, after its flush and before its commit (an AST test requires every
caller of ``run_import`` to call it)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from fastapi import Request
from sqlalchemy.orm import Session

from ..config import Settings
from ..db import Bet, User
from ..deps import write_audit
from ..entitlements.service import entitlements_of
from ..flags import service as flags
from .rules import pairs_for, rules_of
from .service import add_links, lock_user


def tag_new_bets(
    db: Session,
    user: User,
    added: Sequence[Bet],
    now: datetime,
    request: Request | None,
    settings: Settings | None,
    run_id: str | None = None,
) -> int:
    """Apply the account's rules to ``added``; the number of links made. Nothing when no
    bet was added (no query), the flag is off (one flag read), or the plan does not include
    rules (they are kept, not applied)."""
    if not added:
        return 0
    if not flags.is_enabled(db, "bet_tags", settings):
        return 0
    if not entitlements_of(db, user, now, settings).check("bet_tags.rules").enabled:
        return 0
    lock_user(db, user.id)
    rules = rules_of(db, user.id)
    if not rules:
        return 0
    tally = add_links(db, user.id, pairs_for(rules, added), "rule", now)
    if tally.linked:
        write_audit(
            db,
            request,
            "bet_tag_rule.sync_apply",
            user_id=user.id,
            entity_type="sync_run",
            entity_id=run_id,
            details={
                "bets": len(added),
                "rules": len(rules),
                "linked": tally.linked,
                "skipped_full": tally.skipped_full,
            },
        )
    return tally.linked
