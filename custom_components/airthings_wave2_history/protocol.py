"""Airthings Wave 2 (Wave Radon, "GriffinWave2") stored-history protocol.

Pure Python, no Home Assistant imports, so it is unit-testable offline.

Decoded from captures of a real device; see tests/fixtures/ds0_records.hex.
All multi-byte values are little endian.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

SERVICE_UUID = "b42e4a8e-ade7-11e4-89d3-123b93f75cba"
# Control point: write requests, receive status indications.
ACP_UUID = "b42e50d8-ade7-11e4-89d3-123b93f75cba"
# Record stream: one 230-byte notification per hourly record.
ASR_UUID = "b42e538a-ade7-11e4-89d3-123b93f75cba"
LATEST_UUID = "b42e4dcc-ade7-11e4-89d3-123b93f75cba"

RECORD_LEN = 230
SAMPLES_PER_RECORD = 12
SAMPLE_SECONDS = 300
RECORD_SECONDS = SAMPLES_PER_RECORD * SAMPLE_SECONDS  # 3600

NO_TIME = 0xFFFFFFFF


def build_get_all_records(dataset_id: int = 0) -> bytes:
    """Read-only 'getAllRecords' request the Airthings app itself sends."""
    return bytes([1, 1, 0, 0, dataset_id & 0xFF, 0, 0, 0, 0])


@dataclass(frozen=True)
class AcpStatus:
    """Indication sent on the control point when a transfer finishes."""

    ok: bool
    record_count: int


def parse_acp_status(data: bytes) -> AcpStatus | None:
    """Parse e.g. 01 00 28 00 00 00 -> ok, 40 records."""
    if len(data) < 4 or data[0] != 0x01:
        return None
    return AcpStatus(ok=data[1] == 0, record_count=struct.unpack_from("<H", data, 2)[0])


@dataclass(frozen=True)
class Record:
    """One hourly record: 12 samples at 5 minute spacing."""

    index: int
    radon_counts: tuple[int, ...]  # alpha pulse counts per 5 min bin
    radon_1day_bq: int  # Bq/m3, device computed 1-day average
    radon_longterm_bq: int  # Bq/m3, device computed long-term average
    temperature_c: tuple[float, ...]
    humidity: tuple[float, ...]  # percent
    light: tuple[int, ...]  # raw device units, scale not calibrated
    battery_mv: int
    base_time: int | None  # unix time of the last time sync, if stamped
    counter_a: int  # meaning unknown (small running counter)
    counter_b: int  # meaning unknown (small counter)


def parse_record(data: bytes) -> Record:
    """Decode one 230-byte ASR notification."""
    if len(data) != RECORD_LEN:
        raise ValueError(f"record must be {RECORD_LEN} bytes, got {len(data)}")
    counts = tuple(data[0:12])
    counter_a, counter_b, r1d, rlt = struct.unpack_from("<4H", data, 12)
    temps = struct.unpack_from("<12H", data, 20)
    hum = tuple(b / 2 for b in data[44:56])
    light = tuple(data[200:212])
    (base,) = struct.unpack_from("<I", data, 218)
    (batt,) = struct.unpack_from("<H", data, 224)
    (index,) = struct.unpack_from("<H", data, 228)
    return Record(
        index=index,
        radon_counts=counts,
        radon_1day_bq=r1d,
        radon_longterm_bq=rlt,
        temperature_c=tuple(round(t / 100 - 273.15, 2) for t in temps),
        humidity=hum,
        light=light,
        battery_mv=batt,
        base_time=None if base == NO_TIME else base,
        counter_a=counter_a,
        counter_b=counter_b,
    )


def parse_records(packets: list[bytes]) -> list[Record]:
    """Decode all notifications of one transfer, ordered by record index."""
    return sorted((parse_record(p) for p in packets), key=lambda r: r.index)


@dataclass
class HourStat:
    """Hourly aggregate suitable for HA long-term statistics."""

    start: datetime  # top of the hour, UTC
    mean: float
    min: float
    max: float
    complete: bool = True


@dataclass
class HourlySeries:
    temperature: list[HourStat] = field(default_factory=list)
    humidity: list[HourStat] = field(default_factory=list)
    radon_1day: list[HourStat] = field(default_factory=list)
    radon_longterm: list[HourStat] = field(default_factory=list)
    light: list[HourStat] = field(default_factory=list)


def _agg(start: datetime, values: list[float]) -> HourStat:
    return HourStat(start, sum(values) / len(values), min(values), max(values))


def to_hourly(records: list[Record], t0: datetime) -> HourlySeries:
    """Aggregate to clock hours.

    t0 is the wall-clock time of sample 0 of record 0 (any tz-aware datetime).
    Samples are placed at t0 + index*3600 + k*300 s, then bucketed by UTC
    clock hour so a record that straddles an hour boundary is split.
    """
    if t0.tzinfo is None:
        raise ValueError("t0 must be timezone aware")
    t0 = t0.astimezone(UTC)
    buckets: dict[str, dict[datetime, list[float]]] = {
        k: {} for k in ("temperature", "humidity", "radon_1day", "radon_longterm", "light")
    }
    for rec in records:
        for k in range(SAMPLES_PER_RECORD):
            ts = t0 + timedelta(seconds=rec.index * RECORD_SECONDS + k * SAMPLE_SECONDS)
            hour = ts.replace(minute=0, second=0, microsecond=0)
            buckets["temperature"].setdefault(hour, []).append(rec.temperature_c[k])
            buckets["humidity"].setdefault(hour, []).append(rec.humidity[k])
            buckets["light"].setdefault(hour, []).append(float(rec.light[k]))
            buckets["radon_1day"].setdefault(hour, []).append(float(rec.radon_1day_bq))
            buckets["radon_longterm"].setdefault(hour, []).append(
                float(rec.radon_longterm_bq)
            )
    out = HourlySeries()
    for name, per_hour in buckets.items():
        series = getattr(out, name)
        for hour in sorted(per_hour):
            vals = per_hour[hour]
            stat = _agg(hour, vals)
            # a full hour has 12 samples; edge hours are partial
            stat.complete = len(vals) == SAMPLES_PER_RECORD
            series.append(stat)
    return out


class HistoryCollector:
    """Collects the notifications of one getAllRecords transfer.

    Feed ASR notifications to feed_record() and ACP indications to feed_status().
    ``done`` becomes true when the ACP status arrived and every announced record
    was received (or the status reported failure).
    """

    def __init__(self) -> None:
        self.packets: dict[int, bytes] = {}
        self.status: AcpStatus | None = None

    def feed_record(self, data: bytes) -> None:
        if len(data) != RECORD_LEN:
            return
        (index,) = struct.unpack_from("<H", data, 228)
        self.packets[index] = bytes(data)

    def feed_status(self, data: bytes) -> None:
        status = parse_acp_status(data)
        if status is not None:
            self.status = status

    @property
    def done(self) -> bool:
        if self.status is None:
            return False
        if not self.status.ok:
            return True
        return len(self.packets) >= self.status.record_count

    @property
    def ok(self) -> bool:
        return bool(self.status and self.status.ok and self.done)

    def records(self) -> list[Record]:
        return parse_records(list(self.packets.values()))
