"""Request and response bodies of the Quiet Mode routes (F11)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..profile.catalog import QuietSource


class QuietModeUpdate(BaseModel):
    """Start or end the user's own break. Nothing else can be set here."""

    model_config = ConfigDict(extra="forbid")

    on: StrictBool = Field(
        description=(
            "`true` starts the user's own break (it lasts until the user ends it); `false` "
            "ends it. A break Plan Mode started is never ended here."
        )
    )


class QuietModeOut(BaseModel):
    """Quiet Mode for the signed-in user at the time of the request."""

    on: bool = Field(description="Whether Quiet Mode is in effect now, from either source.")
    source: QuietSource | None = Field(
        description=(
            "Who started it: `user` (the user's own break) or `plan` (Plan Mode). `user` "
            "when both are in effect. Null when off."
        )
    )
    since: datetime | None = Field(description="When it started. Null when off.")
    until: datetime | None = Field(
        description=(
            "When it ends by itself. Null when off, and null while a break in effect has no "
            "end; a break the user started never has one."
        )
    )
    own_break: bool = Field(
        description=(
            "The user's own break is in effect: the position of the switch. "
            '`PUT {"on": false}` ends only this.'
        )
    )
    plan_break: bool = Field(
        description="A break Plan Mode started is in effect. It cannot be ended here."
    )
