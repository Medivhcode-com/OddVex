"""Every user-facing sentence of bet tags (F15). Plain and factual (BRAND_VOICE.md); the
copy guard scans this module like every module of the API."""

from __future__ import annotations

from .limits import MAX_TAGS_PER_BET

NAME_PROBLEMS = {
    "empty": "Give the tag a name.",
    "too_long": "A tag name can be at most 40 characters.",
    "control_character": "A tag name can't contain control characters.",
    "folded_too_long": "This tag name is too long once its characters are normalised.",
}
TAG_NAME_TAKEN = "You already have a tag with this name."
TAG_LIMIT_REACHED = "An account can hold at most {limit} tags. Delete one to add another."
RULE_LIMIT_REACHED = "An account can hold at most {limit} rules. Delete one to add another."
RULE_EXISTS = "You already have this rule for this tag."
RULE_EMPTY = "Give the rule at least one condition."
TOO_MANY_TAGS = "A bet can carry at most {limit} tags."
REPEATED_TAG = "Each tag can be given once."
INVALID_CURSOR = "This page link is not valid. Start the export again."
CSV_INVALID_ONE = "The file has 1 problem. Nothing was imported."
CSV_INVALID_MANY = "The file has {count} problems. Nothing was imported."

#: The results by tag: shown under the table, word for word.
RESULTS_NOTE = (
    "ROI is profit divided by the amount staked on a tag's settled bets, leaving out void "
    "bets and bets with no recorded amount, so it can differ from the summary's rows. The "
    "range is a 95% interval from those bets alone; a wide range means the result could "
    "easily be chance. Average CLV compares the price you took with the closing price you "
    "recorded, over the bets that have one. A tag shows figures once it has 30 settled bets "
    "that are not void and have an amount. Past results do not predict future results."
)


def rule_text_problem(field: str, length: int) -> str:
    label = {"sportsbook": "The sportsbook", "sport": "The sport", "market": "The market"}[field]
    return f"{label} must be 1 to {length} characters without control characters."


#: CSV import problems: code -> the sentence shown beside the row and column.
CSV_PROBLEMS = {
    "not_csv": "The file could not be read as CSV.",
    "no_header": "The file has no header row.",
    "unknown_column": "This column is not one OddVex exports.",
    "repeated_column": "This column appears twice.",
    "missing_column": "This column is missing from the header.",
    "columns_out_of_order": "Tag and leg columns must be complete and numbered from 1.",
    "too_many_rows": "A part can hold at most {limit} bets.",
    "wrong_cell_count": "This row does not have one value for each column.",
    "required": "This value is required.",
    "invalid_id": "Use 1 to 120 letters, digits, - or _.",
    "repeated_id": "This bet_id appears twice in the file.",
    "invalid_number": "Use a number such as 25.00.",
    "out_of_range": "This number is outside what can be recorded.",
    "invalid_time": "Use a time such as 2026-03-14T19:30:00Z.",
    "invalid_value": "This value is not one of the allowed values.",
    "too_long": "This text is longer than the column holds.",
    "nul_character": "This text contains a NUL character.",
    "price_mismatch": "The price is not the product of the leg prices.",
    "profit_mismatch": "The profit is not the payout less the stake.",
    "not_settled": "A pending bet has no result, payout, profit or settled time.",
    "invalid_leg": "Legs are numbered from 1 without gaps, and each leg needs a price.",
    "invalid_structured_leg": (
        "This structured leg needs an event, a gradeable market, a valid outcome and, "
        "for a spread or total, a line."
    ),
    "duplicate_tag": "This tag is given twice for the same bet.",
}


def import_summary(
    imported: int, duplicates: int, tags_to_duplicates: int, tags_skipped_full: int = 0
) -> str:
    """The sentence the import answers with."""
    bets = "bet" if imported == 1 else "bets"
    here = "bet" if duplicates == 1 else "bets"
    text = f"Imported {imported} {bets}, skipped {duplicates} already here."
    if tags_to_duplicates:
        tags = "tag" if tags_to_duplicates == 1 else "tags"
        text += f" Added {tags_to_duplicates} {tags} to {here} already here."
    if tags_skipped_full:
        tags = "tag" if tags_skipped_full == 1 else "tags"
        text += f" {tags_skipped_full} {tags} not added: a bet carries at most {MAX_TAGS_PER_BET}."
    return text
