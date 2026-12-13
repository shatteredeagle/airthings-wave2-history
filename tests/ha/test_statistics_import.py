"""Pure-function tests for statistics_import (plain dicts, no recorder)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from custom_components.airthings_wave2_history import statistics_import as si
from custom_components.airthings_wave2_history.const import (
    IMPORT_BOTH,
    IMPORT_ENTITY,
    IMPORT_EXTERNAL,
)
from custom_components.airthings_wave2_history.protocol import HourlySeries, HourStat

NOW = datetime(2026, 12, 13, 18, 37, 12, tzinfo=UTC)


def _stat(hour: int, day: int = 13, complete: bool = True, value: float = 20.0) -> HourStat:
    return HourStat(
        datetime(2026, 12, day, hour, tzinfo=UTC), value, value - 1, value + 1, complete
    )


def test_cutoff_is_two_hours_back_on_the_hour():
    assert si.cutoff(NOW) == datetime(2026, 12, 13, 16, tzinfo=UTC)


def test_cutoff_converts_other_timezones():
    local = NOW.astimezone(timezone(timedelta(hours=-5)))
    assert si.cutoff(local) == datetime(2026, 12, 13, 16, tzinfo=UTC)


def test_usable_drops_incomplete_and_recent_hours():
    stats = [
        _stat(14),
        _stat(15, complete=False),
        _stat(16),
        _stat(17),  # previous hour: recorder compiles it itself
        _stat(18),  # current hour
    ]
    assert [s.start.hour for s in si.usable(stats, NOW)] == [14, 16]


def test_rows_rounds_to_three_places():
    out = si.rows([HourStat(datetime(2026, 12, 13, 1, tzinfo=UTC), 1.23456, 1.0004, 2.9996)])
    assert out == [{"start": datetime(2026, 12, 13, 1, tzinfo=UTC), "mean": 1.235, "min": 1.0, "max": 3.0}]


def test_external_id_format():
    ch = si.CHANNELS[0]
    assert si.external_id("AA:BB:CC:DD:EE:FF", ch) == "airthings_wave2_history:aabbccddeeff_temperature"


def _series() -> HourlySeries:
    s = HourlySeries()
    s.temperature = [_stat(10), _stat(11)]
    s.humidity = [_stat(10, value=40)]
    s.radon_1day = [_stat(17)]  # all after the cutoff -> no job
    return s


ENTITIES = {"temperature": "sensor.core_temp", "humidity": None, "radon_1day": "sensor.r1"}


def test_plan_both():
    jobs = si.build_plan(_series(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_BOTH, ENTITIES)
    got = [(j["kind"], j["statistic_id"]) for j in jobs]
    assert got == [
        ("external", "airthings_wave2_history:aabbccddeeff_temperature"),
        ("entity", "sensor.core_temp"),
        ("external", "airthings_wave2_history:aabbccddeeff_humidity"),
    ]
    assert len(jobs[0]["rows"]) == 2


def test_plan_external_only():
    jobs = si.build_plan(_series(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_EXTERNAL, ENTITIES)
    assert {j["kind"] for j in jobs} == {"external"}
    assert len(jobs) == 2


def test_plan_entity_only_skips_channels_without_core_entity():
    jobs = si.build_plan(_series(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_ENTITY, ENTITIES)
    assert [j["statistic_id"] for j in jobs] == ["sensor.core_temp"]


def test_plan_empty_series():
    assert si.build_plan(HourlySeries(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_BOTH, {}) == []


def test_metadata_builders():
    ext_job = si.build_plan(_series(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_EXTERNAL, {})[0]
    meta = si.external_metadata(ext_job, "Wave")
    assert meta["source"] == "airthings_wave2_history"
    assert meta["unit_of_measurement"] == "°C"
    assert meta["unit_class"] == "temperature"
    assert meta["statistic_id"] == ext_job["statistic_id"]

    ent_job = si.build_plan(_series(), "AA:BB:CC:DD:EE:FF", NOW, IMPORT_ENTITY, ENTITIES)[0]
    fresh = si.entity_metadata(ent_job, None)
    assert fresh["source"] == "recorder" and fresh["statistic_id"] == "sensor.core_temp"
    reused = si.entity_metadata(ent_job, {"name": "x", "unit_of_measurement": "°F", "source": "recorder"})
    assert reused["unit_of_measurement"] == "°F" and reused["name"] == "x"


def test_convert_rows_c_to_f_and_bq_to_pci():
    rows = [{"start": None, "mean": 20.0, "min": 19.0, "max": 21.0}]
    out = si.convert_rows(rows, "°C", "°F", "temperature")
    assert out[0]["mean"] == 68.0 and out[0]["min"] == 66.2
    r = si.convert_rows([{"start": None, "mean": 37.0, "min": 37.0, "max": 74.0}], "Bq/m³", "pCi/L", "radiation_concentration")
    assert r[0]["mean"] == 1.0 and r[0]["max"] == 2.0
    assert si.convert_rows(rows, "°C", "°C", "temperature") is rows
    assert si.convert_rows(rows, "°C", "furlongs", None) is None
