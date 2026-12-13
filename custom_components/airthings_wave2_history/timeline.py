"""Turn record indices into wall-clock time.

Verified on a real device (see SPEC.md): the uint32 stored in each record is the
extrapolated start time of record index 0, so record ``i`` starts at
``base + i*3600`` and sample ``k`` at ``+ k*300``. Records written before the
device clock was set carry 0xFFFFFFFF; they share the next valid base.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .protocol import RECORD_SECONDS, Record


class ClockUnset(Exception):
    """No record carries a valid base time (device clock never set)."""


def resolve_t0(records: list[Record], now: datetime) -> datetime:
    """Wall-clock time of sample 0 of record 0 (UTC)."""
    ordered = sorted(records, key=lambda r: r.index)
    base = next((r.base_time for r in ordered if r.base_time), None)
    if base is None:
        raise ClockUnset("device clock was never set; cannot date the records")
    t0 = datetime.fromtimestamp(base, tz=UTC)
    newest_end = t0 + timedelta(seconds=(ordered[-1].index + 1) * RECORD_SECONDS)
    if newest_end > now.astimezone(UTC) + timedelta(hours=1):
        raise ClockUnset("record times are in the future; device clock looks wrong")
    return t0
