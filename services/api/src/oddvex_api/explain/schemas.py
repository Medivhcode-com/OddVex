"""Request and response models of Tap to Explain (F07)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from ..provenance.schemas import Marker, ProvenanceOut
from ..schemas import PriceOut

_PATH = Field(
    max_length=300,
    description=(
        "The figure's path in the object that holds it, with list levels as indexes, for "
        "example `holds[1].hold`; the last list level may be `*` for one plotted series."
    ),
)
_SHOWN = Field(description="The value the screen shows, exactly as the API returned it.")
_INCLUDE = Field(
    default=False,
    description="Also return the explanation's own record (the part of the provenance it uses).",
)


class ExplainRequest(BaseModel):
    provenance: ProvenanceOut = Field(
        description=(
            "The `provenance` member of the object holding the figure, as received, with its "
            "`carrier` and `tag`."
        )
    )
    path: str = _PATH
    shown: Any = _SHOWN
    include_record: bool = _INCLUDE


class BetExplainRequest(BaseModel):
    source: Literal["bet", "summary", "analytics", "tag_results"] = Field(
        description=(
            "Which of your tracker answers holds the figure. `tag_results` (bet tags) needs "
            "the `bet_tags` flag and the `bet_tags.results` feature."
        )
    )
    bet_id: str | None = Field(
        default=None, max_length=64, description="The bet, when `source` is `bet`."
    )
    path: str = _PATH
    shown: Any = _SHOWN
    include_record: bool = _INCLUDE

    @model_validator(mode="after")
    def _bet_id_with_bet(self) -> BetExplainRequest:
        if (self.source == "bet") != (self.bet_id is not None):
            raise ValueError("bet_id is required exactly when source is bet")
        return self


class RowOut(BaseModel):
    label: str
    value: str = Field(description="The recorded value as text, written verbatim.")


class InputOut(BaseModel):
    name: str = Field(description="The input's name in the record.")
    label: str
    rows: list[RowOut]
    more: int = Field(description="Items of this input not listed (at most 100 rows are).")


class SubjectOut(BaseModel):
    path: str = Field(description="What the figure belongs to: a label's pattern.")
    value: str | int | float | bool | None


class BookOut(BaseModel):
    key: str
    name: str | None = Field(description="The book's display name; null for one not listed.")


class StepOut(BaseModel):
    method: str
    version: int
    output: str
    name: str
    summary: list[str]
    formula: str
    stored_at: datetime | None = None
    arguments: list[RowOut]


class ExplanationOut(BaseModel):
    """How one figure was worked out, generated from its provenance. Every number in it
    is a recorded input written verbatim or the figure itself."""

    path: str
    method: str | None = Field(description="Method id; null for a figure without a record.")
    version: int | None = Field(description="The method version the figure's call records.")
    output: str | None
    name: str
    summary: list[str] = Field(description="Two plain lines.")
    formula: str | None
    unrecorded: Marker | None = Field(
        description="Set for a stored figure whose computation was not recorded."
    )
    value: PriceOut | dict[str, Any] | list[Any] | bool | int | float | str | None = Field(
        description="The figure, re-run from its record (or read from the sealed answer)."
    )
    value_text: str | None = Field(description="The figure written verbatim.")
    subjects: list[SubjectOut] = Field(description="What the figure belongs to.")
    as_of: datetime = Field(description="The data time: the clock of the figure's calls.")
    stored_at: datetime | None = Field(description="When a stored figure was computed and written.")
    steps: list[StepOut] = Field(description="Earlier calls whose output this one used.")
    arguments: list[RowOut]
    inputs: list[InputOut]
    source_books: list[BookOut] = Field(description="Every book whose data the calculation used.")
    record: ProvenanceOut | None = Field(
        description="The explanation's own record; only with `include_record`."
    )
    data_mode: str = Field(description="Reported by the active data provider.")


class WhyRuleOut(BaseModel):
    key: str = Field(examples=["value.row"])
    version: int
    title: str
    summary: list[str] = Field(description="Two plain lines.")


class WhyCatalogOut(BaseModel):
    rules: list[WhyRuleOut]
