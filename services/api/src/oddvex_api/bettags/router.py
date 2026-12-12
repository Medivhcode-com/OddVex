"""Bet tags routes (F15), behind the ``bet_tags`` flag (404 while off, to visitors too) and
the ``bet_tags`` entitlement. Every query is scoped to the signed-in account; another
account's tag, rule or bet is 404, as a missing one. The CSV routes are in
``bets/router.py`` (they sit under ``/v1/bets`` before ``/{bet_id}``)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request, Response

from ..deps import CurrentUserDep, DbDep, NowDep, SettingsDep, write_audit
from ..entitlements.service import Access, require_entitlement
from ..errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_RESPONSE, ErrorResponse
from ..flags.service import require_flag
from ..provenance.deps import ProvBuildDep, checked
from ..ratelimit import user_rate_limit
from . import results, rules, service
from .limits import IMPORT_BODY_MARGIN, MAX_RULES, MAX_TAGS, MAX_TAGS_PER_BET, NAME_LENGTH
from .schemas import (
    BetTagIn,
    BetTagLimitsOut,
    BetTagListOut,
    BetTagOut,
    BetTagRuleApplyOut,
    BetTagRuleCreatedOut,
    BetTagRuleIn,
    BetTagRuleOut,
    BetTagsIn,
    BetTagsOfBetOut,
    RuleApplyCountsOut,
    TagResultsOut,
)

router = APIRouter(
    tags=["bet-tags"],
    responses=AUTH_ERROR_RESPONSES,
    # The flag first, so a visitor also gets 404 while it is off.
    dependencies=[Depends(require_flag("bet_tags")), Depends(require_entitlement("bet_tags"))],
)

_WRITE_LIMIT = Depends(user_rate_limit("writes"))
_DISABLED: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "The feature is switched off, or not found"}
}
_CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorResponse,
        "description": (
            "`tag_name_taken`, `tag_limit_reached`, `rule_exists` or `rule_limit_reached`"
        ),
    }
}
_PLAN: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorResponse, "description": "`plan_required` or `allowance_reached`"}
}
TagId = Annotated[str, Path(max_length=32)]
RuleId = Annotated[str, Path(max_length=32)]
BetId = Annotated[str, Path(max_length=32)]
AccessDep = Annotated[Access, Depends(require_entitlement("bet_tags"))]


def _tag_out(tag: Any, count: int) -> BetTagOut:
    return BetTagOut(id=tag.id, name=tag.name, bet_count=count, created_at=tag.created_at)


def _rule_out(rule: Any) -> BetTagRuleOut:
    return BetTagRuleOut.model_validate(
        {
            "id": rule.id,
            "tag_id": rule.tag_id,
            "conditions": rule.conditions,
            "created_at": rule.created_at,
        }
    )


def _counts(tally: rules.ApplyTally) -> dict[str, int]:
    return {
        "examined": tally.examined,
        "matched": tally.matched,
        "linked": tally.linked,
        "already_linked": tally.already,
        "skipped_full": tally.skipped_full,
    }


# ------------------------------------------------------------------------ tags
@router.get(
    "/bet-tags",
    response_model=BetTagListOut,
    operation_id="list_bet_tags",
    summary="Your bet tags, with how many bets carry each",
    description=(
        "Tags are private labels for your own bets. Listed in name order. `limits` gives "
        "the caps that apply whatever the plan."
    ),
    responses=_DISABLED,
)
def list_bet_tags(user: CurrentUserDep, db: DbDep, settings: SettingsDep) -> BetTagListOut:
    counts = service.bet_counts(db, user.id)
    return BetTagListOut(
        tags=[_tag_out(tag, counts.get(tag.id, 0)) for tag in service.tags_of(db, user.id)],
        limits=BetTagLimitsOut(
            tags_per_account=MAX_TAGS,
            tags_per_bet=MAX_TAGS_PER_BET,
            rules_per_account=MAX_RULES,
            name_length=NAME_LENGTH,
            import_body_bytes=settings.max_body_bytes - IMPORT_BODY_MARGIN,
        ),
    )


@router.post(
    "/bet-tags",
    response_model=BetTagOut,
    status_code=201,
    operation_id="create_bet_tag",
    summary="Create a tag",
    description=(
        "The free plan includes a set number of tags (`GET /v1/me/entitlements`, feature "
        "`bet_tags`): beyond it this answers 403 `allowance_reached`. Every account holds "
        "at most 100 tags (409 `tag_limit_reached`). A name already used, whatever its case "
        "or spacing, is 409 `tag_name_taken` (accents count); a name that cannot be stored is 422 "
        "`invalid_tag_name` with `details.reason`."
    ),
    responses={**_DISABLED, **_PLAN, **_CONFLICT, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def create_bet_tag(
    body: BetTagIn,
    user: CurrentUserDep,
    db: DbDep,
    request: Request,
    now: NowDep,
    access: AccessDep,
) -> BetTagOut:
    tag = service.create_tag(db, user.id, body.name, access, now)
    out = _tag_out(tag, 0)
    write_audit(
        db, request, "bet_tag.create", user_id=user.id, entity_type="bet_tag", entity_id=tag.id
    )
    db.commit()
    return out


@router.patch(
    "/bet-tags/{tag_id}",
    response_model=BetTagOut,
    operation_id="rename_bet_tag",
    summary="Rename a tag",
    responses={**_DISABLED, **_CONFLICT, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def rename_bet_tag(
    tag_id: TagId, body: BetTagIn, user: CurrentUserDep, db: DbDep, request: Request
) -> BetTagOut:
    tag = service.rename_tag(db, user.id, tag_id, body.name)
    out = _tag_out(tag, service.bet_counts(db, user.id).get(tag.id, 0))
    write_audit(
        db, request, "bet_tag.rename", user_id=user.id, entity_type="bet_tag", entity_id=tag.id
    )
    db.commit()
    return out


@router.delete(
    "/bet-tags/{tag_id}",
    status_code=204,
    operation_id="delete_bet_tag",
    summary="Delete a tag",
    description="Removes the tag from every bet and deletes its rules. The bets are kept.",
    responses={**_DISABLED, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def delete_bet_tag(tag_id: TagId, user: CurrentUserDep, db: DbDep, request: Request) -> Response:
    service.delete_tag(db, user.id, tag_id)
    write_audit(
        db, request, "bet_tag.delete", user_id=user.id, entity_type="bet_tag", entity_id=tag_id
    )
    db.commit()
    return Response(status_code=204)


@router.put(
    "/bets/{bet_id}/tags",
    response_model=BetTagsOfBetOut,
    operation_id="set_bet_tags",
    summary="Set a bet's tags",
    description=(
        "Replaces the bet's tags with the ones given (at most 5; 422 `too_many_tags`). A "
        "repeated id is 422 `repeated_tag`; an id that is not one of your tags is 404."
    ),
    responses={**_DISABLED, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def set_bet_tags(
    bet_id: BetId, body: BetTagsIn, user: CurrentUserDep, db: DbDep, request: Request, now: NowDep
) -> BetTagsOfBetOut:
    tag_ids = service.set_bet_tags(db, user.id, bet_id, body.tag_ids, now)
    write_audit(
        db,
        request,
        "bet.tags_set",
        user_id=user.id,
        entity_type="bet",
        entity_id=bet_id,
        details={"tags": len(tag_ids)},
    )
    db.commit()
    return BetTagsOfBetOut(bet_id=bet_id, tag_ids=tag_ids)


# ----------------------------------------------------------------------- rules
@router.get(
    "/bet-tags/rules",
    response_model=list[BetTagRuleOut],
    operation_id="list_bet_tag_rules",
    summary="Your bulk tag rules, oldest first",
    description=(
        "Listed whatever the plan, so rules kept after a downgrade can be seen and deleted."
    ),
    responses=_DISABLED,
)
def list_bet_tag_rules(user: CurrentUserDep, db: DbDep) -> list[BetTagRuleOut]:
    return [_rule_out(rule) for rule in rules.rules_of(db, user.id)]


@router.post(
    "/bet-tags/rules",
    response_model=BetTagRuleCreatedOut,
    status_code=201,
    operation_id="create_bet_tag_rule",
    summary="Create a bulk tag rule",
    description=(
        "A rule tags every bet that meets all of its conditions: the bets already in your "
        "account (unless `apply_to_existing` is false) and the bets each later sync "
        "imports. Text conditions match whatever the case and spacing (accents count); "
        "`market` matches any leg. A bet carries at most 5 tags: matching bets that "
        "already carry 5 are counted in `skipped_full`. At most 20 rules (409 "
        "`rule_limit_reached`); the same rule twice is 409 `rule_exists`; no condition is "
        "422 `invalid_rule`."
    ),
    responses={**_DISABLED, **_PLAN, **_CONFLICT, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT, Depends(require_entitlement("bet_tags.rules"))],
)
def create_bet_tag_rule(
    body: BetTagRuleIn, user: CurrentUserDep, db: DbDep, request: Request, now: NowDep
) -> BetTagRuleCreatedOut:
    data = rules.canonical(body.conditions)
    service.lock_user(db, user.id)
    service.owned_tag(db, user.id, body.tag_id)
    rule = rules.create_rule(db, user.id, body.tag_id, data, now)
    applied = rules.apply_rule(db, user.id, rule, now) if body.apply_to_existing else None
    out = BetTagRuleCreatedOut(
        rule=_rule_out(rule),
        applied=RuleApplyCountsOut(**_counts(applied)) if applied is not None else None,
    )
    write_audit(
        db,
        request,
        "bet_tag_rule.create",
        user_id=user.id,
        entity_type="bet_tag_rule",
        entity_id=rule.id,
        details={"tag_id": rule.tag_id, **({"linked": applied.linked} if applied else {})},
    )
    db.commit()
    return out


@router.delete(
    "/bet-tags/rules/{rule_id}",
    status_code=204,
    operation_id="delete_bet_tag_rule",
    summary="Delete a bulk tag rule",
    description="The tags it gave stay on their bets.",
    responses={**_DISABLED, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT],
)
def delete_bet_tag_rule(
    rule_id: RuleId, user: CurrentUserDep, db: DbDep, request: Request
) -> Response:
    service.lock_user(db, user.id)
    rule = rules.owned_rule(db, user.id, rule_id)
    db.delete(rule)
    write_audit(
        db,
        request,
        "bet_tag_rule.delete",
        user_id=user.id,
        entity_type="bet_tag_rule",
        entity_id=rule_id,
    )
    db.commit()
    return Response(status_code=204)


@router.post(
    "/bet-tags/rules/{rule_id}/apply",
    response_model=BetTagRuleApplyOut,
    operation_id="apply_bet_tag_rule",
    summary="Apply a bulk tag rule to every bet in your account",
    description="Adds the rule's tag to every matching bet; running it again adds nothing new.",
    responses={**_DISABLED, **_PLAN, **RATE_LIMIT_RESPONSE},
    dependencies=[_WRITE_LIMIT, Depends(require_entitlement("bet_tags.rules"))],
)
def apply_bet_tag_rule(
    rule_id: RuleId, user: CurrentUserDep, db: DbDep, request: Request, now: NowDep
) -> BetTagRuleApplyOut:
    service.lock_user(db, user.id)
    rule = rules.owned_rule(db, user.id, rule_id)
    tally = rules.apply_rule(db, user.id, rule, now)
    out = BetTagRuleApplyOut(rule_id=rule.id, **_counts(tally))
    write_audit(
        db,
        request,
        "bet_tag_rule.apply",
        user_id=user.id,
        entity_type="bet_tag_rule",
        entity_id=rule.id,
        details={"matched": tally.matched, "linked": tally.linked},
    )
    db.commit()
    return out


# --------------------------------------------------------------------- results
@router.get(
    "/bet-tags/results",
    response_model=TagResultsOut,
    operation_id="get_bet_tag_results",
    summary="ROI with a 95% interval and average CLV for each of your tags",
    description=(
        "Computed from your settled bets only, by `tracker.tag_results`. A tag's money "
        "figures need `min_settled_bets` settled bets that are not void and have a "
        "recorded amount (`counted`); below that `status` is `not_enough_data` and they are "
        "null. Average CLV has its own sample (`clv_sample`) against the same threshold. "
        "Rows are in tag name order. Past results do not predict future results."
    ),
    responses={**_DISABLED, **_PLAN},
    dependencies=[Depends(require_entitlement("bet_tags.results"))],
)
def get_bet_tag_results(
    user: CurrentUserDep, db: DbDep, now: NowDep, prov: ProvBuildDep
) -> TagResultsOut:
    return checked(prov, results.tag_results(db, user.id, now, prov))
