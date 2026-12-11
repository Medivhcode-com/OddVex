"""Request and response bodies of the profile routes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..api.schemas import DataMode
from ..schemas import SportsbookRef
from .catalog import (
    DEFAULT_DISPLAY_MODE,
    DEFAULT_ODDS_FORMAT,
    MAX_BOOK_KEY_LENGTH,
    MAX_BOOKS_HELD,
    MAX_UNIT_SIZE,
    UNKNOWN_STATE,
    DisplayModeName,
    OddsFormatName,
    PlanMode,
    QuietSource,
    StateCode,
)

_STATE_NOTE = (
    "`unknown`, or a US state code (the 50 states and `DC`). It is what the user tells "
    "OddVex and is not checked against their location. Features that depend on state "
    "rules stay hidden while it is `unknown`."
)
_ODDS_NOTE = (
    "`american`, `decimal` or `implied_probability`. Implied probability is 1 divided by "
    "the decimal price; it includes the sportsbook's margin, so it is not the chance of "
    "winning. Every price in the API already carries all three; nothing is converted here."
)
_DISPLAY_NOTE = (
    "`standard`, or `clear` (Clear Mode: high contrast, labelled best and stale prices, "
    "throttled spoken updates). `clear` is accepted and answered only while Clear Mode "
    "is available."
)
_BOOKS_NOTE = (
    f"Sportsbook keys of the data provider, at most {MAX_BOOKS_HELD}, in the provider's order."
)


class QuietOut(BaseModel):
    """Quiet Mode at the time of the request. Read-only on this route."""

    on: bool = Field(description="Whether Quiet Mode is in effect now.")
    source: QuietSource | None = Field(
        description=(
            "Who started it: `user` (the user's own break) or `plan` (Plan Mode). `user` "
            "when both are in effect. Null when off."
        )
    )
    since: datetime | None = Field(description="When it started. Null when off.")
    until: datetime | None = Field(
        description="When it ends by itself. Null when off, and null when it has no end."
    )


class ProfileSettingsOut(BaseModel):
    """One user's profile settings: the same document on every client."""

    version: int = Field(
        description=(
            "Plus 1 on every write that changes something; 0 for a user who has set "
            "nothing. Of two documents a client keeps the one with the higher version, "
            "and of two with the same version the one it received later."
        )
    )
    updated_at: datetime | None = Field(description="Null for a user who has set nothing.")
    state: StateCode = Field(description=_STATE_NOTE)
    books_held: list[str] = Field(description=_BOOKS_NOTE)
    odds_format: OddsFormatName | None = Field(
        description=(
            _ODDS_NOTE + " Null until the user chooses a format: each client then shows "
            "the format saved on that device. Only a `PATCH` that sends `odds_format` "
            "sets it; changing another setting, or a quiet or Plan Mode written on the "
            "server, leaves it null. Once set it is the format on every client."
        )
    )
    unit_size: float | None = Field(
        description="The user's usual stake in US dollars. Null when not set. Not a limit."
    )
    display_mode: DisplayModeName = Field(description=_DISPLAY_NOTE)
    quiet: QuietOut
    plan_mode: PlanMode = Field(
        description="Whether Plan Mode is switched on. Read-only on this route."
    )
    dollar_view: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Dollar View (F06): whether this account wants prices restated as dollars "
            "risked, dollars won and the expected cost per $100 against a consensus "
            "estimate. A client that reads `true` adds `dollar_view=true` to the requests "
            "of the odds, value, prop, tracker and calculator screens. Present only while "
            "the `dollar_view` flag is on; `false` until the user turns it on."
        ),
    )


def _no_default(schema: dict[str, Any]) -> None:
    """A field left out of the body is left unchanged; the schema must not suggest that
    leaving it out sets a default."""
    schema.pop("default", None)


BookKey = Annotated[str, StringConstraints(min_length=1, max_length=MAX_BOOK_KEY_LENGTH)]


class ProfileSettingsUpdate(BaseModel):
    """Only the fields that are sent change; at least one is required. Send the fields
    the user changed, not the whole document: a field sent with a stale value overwrites
    a newer one. ``null`` is accepted for ``unit_size`` only (it clears it)."""

    model_config = ConfigDict(extra="forbid")

    # The defaults below are never stored: ``sent()`` returns only what the body
    # carried. They exist so that the types are not nullable and ``null`` is a 422.
    state: StateCode = Field(
        default=UNKNOWN_STATE, description=_STATE_NOTE, json_schema_extra=_no_default
    )
    books_held: list[BookKey] = Field(
        default_factory=list,
        max_length=MAX_BOOKS_HELD,
        description=(
            _BOOKS_NOTE + " The list replaces the stored one as a whole. A key the "
            "provider does not have is a 422 `unknown_sportsbook`."
        ),
        json_schema_extra=_no_default,
    )
    odds_format: OddsFormatName = Field(
        default=DEFAULT_ODDS_FORMAT, description=_ODDS_NOTE, json_schema_extra=_no_default
    )
    unit_size: float | None = Field(
        default=None,
        gt=0,
        le=MAX_UNIT_SIZE,
        strict=True,
        description=(
            "US dollars, stored in cents. Null clears it. An amount that rounds to 0.00 "
            "is a 422 `invalid_unit_size`."
        ),
    )
    display_mode: DisplayModeName = Field(
        default=DEFAULT_DISPLAY_MODE,
        description=_DISPLAY_NOTE,
        json_schema_extra=_no_default,
    )

    @model_validator(mode="after")
    def _something_was_sent(self) -> ProfileSettingsUpdate:
        if not self.model_fields_set:
            raise ValueError("send at least one field")
        return self

    def sent(self) -> dict[str, Any]:
        """The fields the body carried, with their values. Nothing else is to be read
        from this object."""
        return {name: getattr(self, name) for name in sorted(self.model_fields_set)}


class ProfileSettingsUpdateBeforeClear(ProfileSettingsUpdate):
    """The body as it was before F08: ``display_mode`` is ``standard`` only. No route
    declares it, so it is not in the OpenAPI document. While the ``clear_mode`` flag is
    off, a ``PATCH`` body that names ``display_mode`` and fails validation is refused
    with this model's errors (``display.errors_before_clear``), so the answer is the one
    given before F08, byte for byte."""

    display_mode: Literal["standard"] = Field(default=DEFAULT_DISPLAY_MODE)  # type: ignore[assignment]


class StateOptionOut(BaseModel):
    code: str
    name: str


class ProfileSettingsOptionsOut(BaseModel):
    """What the profile form offers."""

    states: list[StateOptionOut] = Field(description="The 50 states and DC, by name.")
    unknown_state: str = Field(description="The value that means no state is set.")
    books: list[SportsbookRef] = Field(description="The data provider's sportsbooks, in its order.")
    odds_formats: list[str]
    display_modes: list[str]
    max_books_held: int
    max_unit_size: int
    data_mode: DataMode


class ProfileSettingsExportOut(BaseModel):
    """The stored profile row, column by column, in the account export."""

    state: str
    books_held: list[str]
    odds_format: str | None
    unit_size: float | None
    display_mode: str
    quiet_user_on: bool
    quiet_user_since: datetime | None
    quiet_user_until: datetime | None
    quiet_plan_on: bool
    quiet_plan_since: datetime | None
    quiet_plan_until: datetime | None
    plan_mode: str
    dollar_view: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Present only when the stored Dollar View setting is true (F06).",
    )
    version: int
    created_at: datetime
    updated_at: datetime
