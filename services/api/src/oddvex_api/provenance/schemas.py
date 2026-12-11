"""The provenance member of a response (P0.2) and the declarations on numeric fields."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    StringConstraints,
    WithJsonSchema,
    model_serializer,
)

Marker = Literal["method_not_recorded", "stored_value_differs"]


class _Compact(BaseModel):
    """Members that are ``None`` are left out of the JSON."""

    @model_serializer(mode="wrap")
    def _leave_out_none(self, handler):  # type: ignore[no-untyped-def]  # no annotation: keeps the schema typed
        return {key: value for key, value in handler(self).items() if value is not None}


class ProvenanceCallOut(_Compact):
    method: str = Field(description="Method id, for example `odds.consensus_probability`.")
    version: int = Field(description="Method version. A changed calculation is a new version.")
    inputs: list[str] = Field(description="Names of the entries of `inputs` the call was given.")
    links: dict[str, tuple[int, str]] | None = Field(
        default=None,
        description=(
            "Inputs taken from an earlier call of a stored method: input name to "
            "[call index, output name]."
        ),
    )
    args: dict[str, str | float | int | bool | None] | None = Field(
        default=None, description="Scalar arguments of the call, such as the market."
    )
    as_of: datetime | None = Field(
        default=None,
        description="Only for a stored call: when the stored number was computed and written.",
    )


class ProvenanceFieldOut(_Compact):
    call: int | None = Field(default=None, description="Index into `calls`.")
    output: str | None = Field(default=None, description="The named output of that call.")
    unrecorded: Marker | None = Field(
        default=None,
        description=(
            "Set instead of `call` for a stored number whose computation was not recorded "
            "(`method_not_recorded`) or whose record no longer describes the stored value "
            "(`stored_value_differs`). No method or time is claimed for it."
        ),
    )


class ProvenanceOut(_Compact):
    """How every number of the object holding it was computed.

    `fields` maps the path of each number, and of each label saying what a number refers to
    (a book, an outcome, a leg), relative to this object, with `[*]` for list elements, to the
    output of one call. Running the calls in order on `inputs` (and on earlier outputs, for
    `links`) gives every value at those paths exactly."""

    as_of: datetime = Field(description="The clock when this object's per-request calls ran.")
    inputs: dict[str, Any] = Field(description="Every input of the calls, by name, exactly.")
    calls: list[ProvenanceCallOut]
    fields: dict[str, ProvenanceFieldOut]
    carrier: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "The name of the object's schema, set with `tag` on provenance this API issued "
            "(F07). Send both back unchanged to `POST /v1/explain`."
        ),
    )
    tag: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "A check that this API issued the provenance, unchanged (F07). Absent while "
            "`tap_to_explain` is off, and on a provenance over 120 KiB (the "
            "`POST /v1/explain` body limit less an 8 KiB margin)."
        ),
    )

    _size: int | None = PrivateAttr(default=None)


class CarrierModel(BaseModel):
    """A response model that can carry a ``provenance`` member. Each carrier declares
    ``provenance: ProvenanceOut | None = None`` as its last field; while it is ``None`` the
    key is left out of the JSON, so a response without provenance is byte for byte the
    response before P0.2."""

    @model_serializer(mode="wrap")
    def _leave_out_absent_provenance(self, handler):  # type: ignore[no-untyped-def]  # no annotation: keeps the schema typed
        data = handler(self)
        if data.get("provenance", 0) is None:
            del data["provenance"]
        return data


# --------------------------------------------------------------- declarations
_BOUND = ("derived", "quoted", "entered", "setting")
_EXEMPT = ("identifier", "tally", "echo")


#: The members of an object-valued number (``PriceOut``, F06's ``DollarsOut``): the object
#: is bound as a whole, its members carry this kind.
_MEMBERS = ("price_member", "dollars_member")


def number(
    kind: str,
    *methods: str,
    stored: bool = False,
    reason: str | None = None,
    requested: str | None = None,
) -> dict[str, Any]:
    """``json_schema_extra`` of a numeric (or ``PriceOut``) field: how its value is sourced.

    Bound kinds (``derived``, ``quoted``, ``entered``, ``setting``) list the methods whose
    output it is; exempt kinds (``identifier``, ``tally``, ``echo``) give a reason.
    ``requested`` (F06) names a request option (``dollar_view``): the field is bound only
    in an answer to a request that asked for it, and is absent from every other answer."""
    if requested is not None and kind not in _BOUND:
        raise ValueError("only a bound number can depend on a request option")
    if kind in _BOUND:
        if not methods or reason is not None:
            raise ValueError("a bound number lists its methods")
        spec: dict[str, Any] = {"kind": kind, "methods": list(methods)}
        if stored:
            spec["stored"] = True
        if requested is not None:
            spec["requested"] = requested
    elif kind in _EXEMPT:
        if methods or not reason or stored:
            raise ValueError("an exempt number gives a reason and no method")
        spec = {"kind": kind, "reason": reason}
    elif kind in _MEMBERS:
        spec = {"kind": kind}
    else:
        raise ValueError(f"unknown kind {kind!r}")
    return {"x-oddvex-number": spec}


def subjects(*paths: str, reason: str | None = None) -> dict[str, Any]:
    """``json_schema_extra`` of a model holding numbers: the paths of the values that say
    what its numbers refer to. An empty list needs a reason."""
    if not paths and not reason:
        raise ValueError("an empty subject list needs a reason")
    spec: dict[str, Any] = {"x-oddvex-subject": list(paths)}
    if reason:
        spec["x-oddvex-subject-reason"] = reason
    return spec


# ---------------------------------------------------------- decimal text (F05)
MONEY_PATTERN = r"^-?[0-9]+\.[0-9]{2}$"
RATIO_PATTERN = r"^[0-9]+\.[0-9]+$"

#: An exact amount in dollars and cents, sent as text with exactly two places
#: (``"1145.45"``, ``"-0.01"``, ``"0.00"``). Its JSON schema is a string with
#: ``format: decimal``, which the P0.2 walker treats as a number: a field of this type that
#: an in-scope operation returns must declare ``x-oddvex-number`` like any float.
Money = Annotated[
    str,
    StringConstraints(pattern=MONEY_PATTERN),
    WithJsonSchema({"type": "string", "format": "decimal", "pattern": MONEY_PATTERN}),
]
#: An exact decimal fraction as text (``"0.90"``), also ``format: decimal``.
Ratio = Annotated[
    str,
    StringConstraints(pattern=RATIO_PATTERN),
    WithJsonSchema({"type": "string", "format": "decimal", "pattern": RATIO_PATTERN}),
]
