"""Map decoded hourly series to Home Assistant statistics payloads.

The mapping is pure (plain dicts); the two recorder calls are isolated in
``async_write`` so tests can monkeypatch them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .const import DOMAIN, IMPORT_BOTH, IMPORT_CUTOFF_HOURS, IMPORT_ENTITY, IMPORT_EXTERNAL
from .protocol import HourlySeries, HourStat


@dataclass(frozen=True)
class Channel:
    key: str  # attribute of HourlySeries
    name: str
    unit: str | None
    unit_class: str | None
    core_unique_suffix: str | None  # airthings_ble unique_id is f"{address}_{suffix}"


CHANNELS: tuple[Channel, ...] = (
    Channel("temperature", "Temperature", "°C", "temperature", "temperature"),
    Channel("humidity", "Humidity", "%", None, "humidity"),
    Channel("radon_1day", "Radon 1-day average", "Bq/m³", "radiation_concentration", "radon_1day_avg"),
    Channel("radon_longterm", "Radon long-term average", "Bq/m³", "radiation_concentration", "radon_longterm_avg"),
)


def cutoff(now: datetime) -> datetime:
    """Latest hour start that may be imported."""
    now = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    return now - timedelta(hours=IMPORT_CUTOFF_HOURS)


def usable(stats: list[HourStat], now: datetime) -> list[HourStat]:
    """Complete hours that end before the cutoff."""
    limit = cutoff(now)
    return [s for s in stats if s.complete and s.start <= limit]


def rows(stats: list[HourStat]) -> list[dict]:
    return [
        {"start": s.start, "mean": round(s.mean, 3), "min": round(s.min, 3), "max": round(s.max, 3)}
        for s in stats
    ]


def external_id(address: str, channel: Channel) -> str:
    slug = address.lower().replace(":", "")
    return f"{DOMAIN}:{slug}_{channel.key}"


def build_plan(
    series: HourlySeries,
    address: str,
    now: datetime,
    mode: str,
    entity_ids: dict[str, str | None],
) -> list[dict]:
    """Return a list of {kind, statistic_id, channel, rows} jobs.

    entity_ids maps channel.key -> entity id of the core sensor (or None).
    """
    jobs: list[dict] = []
    for ch in CHANNELS:
        data = rows(usable(getattr(series, ch.key), now))
        if not data:
            continue
        if mode in (IMPORT_BOTH, IMPORT_EXTERNAL):
            jobs.append(
                {"kind": "external", "statistic_id": external_id(address, ch), "channel": ch, "rows": data}
            )
        eid = entity_ids.get(ch.key)
        if mode in (IMPORT_BOTH, IMPORT_ENTITY) and eid:
            jobs.append({"kind": "entity", "statistic_id": eid, "channel": ch, "rows": data})
    return jobs


def external_metadata(job: dict, device_name: str) -> dict:
    from homeassistant.components.recorder.models import StatisticMeanType

    ch: Channel = job["channel"]
    return {
        "mean_type": StatisticMeanType.ARITHMETIC,
        "has_sum": False,
        "name": f"{device_name} {ch.name} (from device history)",
        "source": DOMAIN,
        "statistic_id": job["statistic_id"],
        "unit_class": ch.unit_class,
        "unit_of_measurement": ch.unit,
    }


def entity_metadata(job: dict, existing: dict | None) -> dict:
    """Reuse the stored metadata verbatim so the import never mutates units."""
    from homeassistant.components.recorder.models import StatisticMeanType

    ch: Channel = job["channel"]
    if existing:
        meta = dict(existing)
        meta["source"] = "recorder"
        meta["statistic_id"] = job["statistic_id"]
        return meta
    return {
        "mean_type": StatisticMeanType.ARITHMETIC,
        "has_sum": False,
        "name": None,
        "source": "recorder",
        "statistic_id": job["statistic_id"],
        "unit_class": ch.unit_class,
        "unit_of_measurement": ch.unit,
    }


def convert_rows(
    rows_in: list[dict], from_unit: str | None, to_unit: str | None, unit_class: str | None
) -> list[dict] | None:
    """Convert mean/min/max into the unit an existing statistic is stored in.

    Returns None when the units differ and no converter is known, so the caller
    skips the import instead of writing numbers in the wrong unit.
    """
    if from_unit == to_unit or to_unit is None:
        return rows_in
    from homeassistant.components.recorder.statistics import STATISTIC_UNIT_TO_UNIT_CONVERTER

    converter = STATISTIC_UNIT_TO_UNIT_CONVERTER.get(to_unit)
    if converter is None or from_unit not in getattr(converter, "VALID_UNITS", ()):
        return None
    out = []
    for r in rows_in:
        row = dict(r)
        for key in ("mean", "min", "max"):
            row[key] = round(converter.convert(r[key], from_unit, to_unit), 3)
        out.append(row)
    return out
