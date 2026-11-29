"""Records of stored numbers (P0.2).

A bet's price (when priced from its legs), payout and profit are written together with a
record of the computation that produced them: method, version, computation time, the inputs
it used and the outputs it wrote (exactly the column values, as text). The writers take a
required ``record`` argument: :data:`NO_RECORD` (flag off: the record column is set to NULL,
so a number is never left beside a record that does not describe it) or a :class:`Recorder`
carrying the request clock.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from . import registry
from .codecs import iso

FLAG = "calculation_provenance"


class Recorder:
    """Writes records stamped with the request clock."""

    enabled = True

    def __init__(self, now: datetime) -> None:
        self.now = now

    def run(
        self, method_id: str, input_name: str, inputs: Mapping[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Run the current version of a stored method; return its outputs and the record."""
        method = registry.get(method_id)
        assert method.stored and method.inputs == (input_name,)
        outputs = registry.run(method.id, method.version, **{input_name: dict(inputs)})
        return outputs, {
            "method": method.id,
            "version": method.version,
            "computed_at": iso(self.now),
            "inputs": dict(inputs),
            "outputs": outputs,
        }


class _NoRecord(Recorder):
    enabled = False

    def __init__(self) -> None:
        pass

    def run(
        self, method_id: str, input_name: str, inputs: Mapping[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        method = registry.get(method_id)
        return registry.run(method.id, method.version, **{input_name: dict(inputs)}), None


NO_RECORD: Recorder = _NoRecord()


def record_for(db: Session, now: datetime, settings: Any = None) -> Recorder:
    """The recorder of one write request: one ``feature_flags`` read."""
    from ..flags.service import is_enabled

    return Recorder(now) if is_enabled(db, FLAG, settings) else NO_RECORD
