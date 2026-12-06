"""Slip reader: the text of a bet slip image (F01, Check My Bet).

A reading is lines of text, nothing more: no price, market or match. What the lines say
is decided by OddVex's own deterministic parser (``checkbet/parser.py``), which treats
the text exactly as text a user typed. Choosing a licensed recognition provider is owner
question OQ-51; only a synthetic fixture reader exists.
"""

from __future__ import annotations

from typing import Annotated, Literal, Protocol, runtime_checkable

from pydantic import Field

from .common import FeedProvider, FeedRecord, TextBound

#: The image types a reader may be asked about.
SlipMediaType = Literal["image/png", "image/jpeg", "image/webp"]
SLIP_MEDIA_TYPES: tuple[str, ...] = ("image/png", "image/jpeg", "image/webp")
#: The largest image a reader is asked about, in bytes.
MAX_SLIP_IMAGE_BYTES = 45_000
#: The most lines one reading may hold, and the longest line.
MAX_SLIP_LINES = 40
MAX_SLIP_LINE_CHARS = 200

SlipLine = Annotated[str, TextBound(MAX_SLIP_LINE_CHARS)]


class SlipReading(FeedRecord):
    """The lines read from one image, in order. ``provider_id`` names the image at the
    provider (the fixture uses the image's SHA-256), ``as_of`` is when it was read."""

    media_type: SlipMediaType
    lines: list[SlipLine] = Field(max_length=MAX_SLIP_LINES)


@runtime_checkable
class SlipReaderProvider(FeedProvider, Protocol):
    """Reads the text of a bet slip image. Read-only: the image is the user's own upload,
    and nothing is sent to a sportsbook."""

    def read_slip(self, image: bytes, media_type: str) -> SlipReading | None:
        """The lines of the slip in the image. Unknown looks like ``None``: an image the
        reader cannot read, of a type it does not take, or larger than
        ``MAX_SLIP_IMAGE_BYTES``."""
        ...
