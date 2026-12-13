"""Setup/unload, service, sync manager and statistics tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as real_dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.airthings_wave2_history.ble import DeviceUnavailable
from custom_components.airthings_wave2_history.const import (
    CONF_ADDRESS,
    CONF_IMPORT_MODE,
    DOMAIN,
    IMPORT_BOTH,
    IMPORT_ENTITY,
    IMPORT_EXTERNAL,
)
from custom_components.airthings_wave2_history.protocol import HistoryCollector, Record

from .conftest import ADDRESS, NOW, SLUG

MGR = "custom_components.airthings_wave2_history.manager"
CHANNELS = ("temperature", "humidity", "radon_1day", "radon_longterm")
FIRST_HOUR = datetime(2026, 12, 12, 2, tzinfo=UTC)
LAST_HOUR = datetime(2026, 12, 13, 16, tzinfo=UTC)
EXPECTED_HOURS = 39  # 2026-12-12 02:00 .. 2026-12-13 16:00 inclusive


@pytest.fixture
def frozen_now():
    """manager.dt_util.utcnow() == NOW without touching the global clock."""
    fake = MagicMock(wraps=real_dt_util)
    fake.utcnow.return_value = NOW
    with patch(f"{MGR}.dt_util", fake):
        yield


@pytest.fixture
def download(collector):
    with patch(f"{MGR}.async_download_history", AsyncMock(return_value=collector)) as m:
        yield m


async def _setup(hass, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _ent(hass, platform_unique):
    reg = er.async_get(hass)
    domain, uid = platform_unique
    return reg.async_get_entity_id(domain, DOMAIN, f"{ADDRESS}_{uid}")


async def _stats(hass, ids):
    await async_wait_recording_done(hass)
    return await get_instance(hass).async_add_executor_job(
        lambda: statistics_during_period(
            hass,
            datetime(2026, 12, 1, tzinfo=UTC),
            None,
            set(ids),
            "hour",
            None,
            {"mean", "min", "max"},
        )
    )


async def _meta(hass, ids):
    await async_wait_recording_done(hass)
    return await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids=set(ids))
    )


def _ext_ids():
    return [f"{DOMAIN}:{SLUG}_{c}" for c in CHANNELS]


def _register_core(hass):
    """Pretend core airthings_ble owns temperature and humidity entities."""
    reg = er.async_get(hass)
    out = {}
    for key in ("temperature", "humidity"):
        ent = reg.async_get_or_create(
            "sensor", "airthings_ble", f"{ADDRESS}_{key}", suggested_object_id=f"wave_{key}"
        )
        out[key] = ent.entity_id
    return out


# ---- setup / unload ----------------------------------------------------


async def test_setup_unload_creates_entities(ha_env, hass, mock_entry):
    await _setup(hass, mock_entry)
    assert mock_entry.state is ConfigEntryState.LOADED
    for uid in ("history_last_sync", "history_status", "history_rows", "history_last_record"):
        eid = _ent(hass, ("sensor", uid))
        assert eid, uid
        assert hass.states.get(eid)
    button = _ent(hass, ("button", "history_sync"))
    assert button and hass.states.get(button)
    assert hass.states.get(_ent(hass, ("sensor", "history_status"))).state == "never"

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.NOT_LOADED


# ---- sync --------------------------------------------------------------


async def test_sync_imports_external_statistics(ha_env, hass, mock_entry, download, frozen_now):
    await _setup(hass, mock_entry)
    assert await mock_entry.runtime_data.async_sync() is True

    ids = _ext_ids()
    assert ids[0] == "airthings_wave2_history:aabbccddeeff_temperature"
    stats = await _stats(hass, ids)
    for sid in ids:
        rows = stats[sid]
        assert len(rows) == EXPECTED_HOURS, sid
        assert rows[0]["start"] == FIRST_HOUR.timestamp()
        assert rows[-1]["start"] == LAST_HOUR.timestamp()
        assert all(r["min"] <= r["mean"] <= r["max"] for r in rows)
    # the fixture's last record: radon 1d = 39, long-term = 28 Bq/m3, 19.5 C
    assert stats[ids[2]][-1]["mean"] == pytest.approx(39, abs=2)
    assert stats[ids[3]][-1]["mean"] == pytest.approx(28, abs=2)
    assert 18 < stats[ids[0]][-1]["mean"] < 21

    meta = await _meta(hass, ids)
    assert meta[ids[0]][1]["source"] == DOMAIN
    assert meta[ids[0]][1]["unit_of_measurement"] == "°C"
    assert meta[ids[2]][1]["unit_of_measurement"] == "Bq/m³"
    assert meta[ids[2]][1]["unit_class"] == "radiation_concentration"
    # no entity statistics because no core entities exist
    assert "sensor.wave_temperature" not in await _meta(hass, ["sensor.wave_temperature"])


async def test_sync_is_idempotent(ha_env, hass, mock_entry, download, frozen_now):
    await _setup(hass, mock_entry)
    mgr = mock_entry.runtime_data
    assert await mgr.async_sync()
    first = await _stats(hass, _ext_ids())
    assert await mgr.async_sync()
    second = await _stats(hass, _ext_ids())
    assert first == second
    assert all(len(v) == EXPECTED_HOURS for v in second.values())


async def test_entity_mode_reuses_metadata_and_respects_cutoff(
    ha_env, hass, mock_entry, download, frozen_now
):
    from homeassistant.components.recorder.models import StatisticMeanType
    from homeassistant.components.recorder.statistics import async_import_statistics

    core = _register_core(hass)
    tid = core["temperature"]
    # existing core statistics with a user-specific unit and name
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": "Core temp",
            "source": "recorder",
            "statistic_id": tid,
            "unit_class": "temperature",
            "unit_of_measurement": "°F",
        },
        [{"start": datetime(2026, 12, 10, tzinfo=UTC), "mean": 70.0, "min": 69.0, "max": 71.0}],
    )
    await async_wait_recording_done(hass)

    mock_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_entry, options={CONF_IMPORT_MODE: IMPORT_ENTITY})
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    assert await mock_entry.runtime_data.async_sync()

    stats = await _stats(hass, [tid, core["humidity"], *_ext_ids()])
    assert len(stats[tid]) == EXPECTED_HOURS + 1  # imported hours + the pre-existing row
    assert stats[tid][0]["mean"] == 70.0
    # imported values were converted from degC into the stored degF unit
    assert all(60 < r["mean"] < 80 for r in stats[tid][1:])
    assert max(r["start"] for r in stats[tid]) == LAST_HOUR.timestamp()
    # cutoff: nothing after now - 2h
    assert max(r["start"] for r in stats[tid]) <= (NOW - timedelta(hours=2)).timestamp()
    assert len(stats[core["humidity"]]) == EXPECTED_HOURS
    # entity mode writes no external statistics
    assert not any(sid in stats for sid in _ext_ids())

    meta = await _meta(hass, [tid])
    assert meta[tid][1]["unit_of_measurement"] == "°F"
    assert meta[tid][1]["name"] == "Core temp"


async def test_both_mode_writes_external_and_entity(ha_env, hass, mock_entry, download, frozen_now):
    core = _register_core(hass)
    await _setup(hass, mock_entry)
    assert mock_entry.options.get(CONF_IMPORT_MODE, IMPORT_BOTH) == IMPORT_BOTH
    assert await mock_entry.runtime_data.async_sync()
    stats = await _stats(hass, [core["temperature"], *_ext_ids()])
    assert core["temperature"] in stats
    assert all(sid in stats for sid in _ext_ids())


async def test_external_mode_skips_entity(ha_env, hass, mock_entry, download, frozen_now):
    core = _register_core(hass)
    mock_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_entry, options={CONF_IMPORT_MODE: IMPORT_EXTERNAL})
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    assert await mock_entry.runtime_data.async_sync()
    stats = await _stats(hass, [core["temperature"], *_ext_ids()])
    assert core["temperature"] not in stats
    assert _ext_ids()[0] in stats


async def test_sensors_update_after_sync(ha_env, hass, mock_entry, download, frozen_now):
    await _setup(hass, mock_entry)
    assert await mock_entry.runtime_data.async_sync()
    await hass.async_block_till_done()
    g = lambda uid: hass.states.get(_ent(hass, ("sensor", uid)))  # noqa: E731
    assert g("history_status").state == "ok"
    assert g("history_last_sync").state == NOW.isoformat()
    assert int(g("history_rows").state) == EXPECTED_HOURS * len(CHANNELS)
    assert int(mock_entry.runtime_data.state["records_last"]) == 40
    # base 2026-12-12T01:24:57Z + 40 h
    assert g("history_last_record").state == "2026-12-13T17:24:57+00:00"


async def test_device_unavailable_sets_busy(ha_env, hass, mock_entry, frozen_now):
    await _setup(hass, mock_entry)
    with patch(f"{MGR}.async_download_history", AsyncMock(side_effect=DeviceUnavailable("busy"))):
        assert await mock_entry.runtime_data.async_sync() is False
    await hass.async_block_till_done()
    st = hass.states.get(_ent(hass, ("sensor", "history_status")))
    assert st.state == "busy"
    assert st.attributes["last_error"] == "busy"


async def test_unexpected_error_sets_error(ha_env, hass, mock_entry, frozen_now):
    await _setup(hass, mock_entry)
    with patch(f"{MGR}.async_download_history", AsyncMock(side_effect=RuntimeError("boom"))):
        assert await mock_entry.runtime_data.async_sync() is False
    await hass.async_block_till_done()
    assert hass.states.get(_ent(hass, ("sensor", "history_status"))).state == "error"


async def test_no_records_sets_error(ha_env, hass, mock_entry, frozen_now):
    await _setup(hass, mock_entry)
    empty = HistoryCollector()
    with patch(f"{MGR}.async_download_history", AsyncMock(return_value=empty)):
        assert await mock_entry.runtime_data.async_sync() is False
    assert mock_entry.runtime_data.state["last_status"] == "error"


async def test_clock_unset_sets_error(ha_env, hass, mock_entry, collector, frozen_now):
    await _setup(hass, mock_entry)
    import dataclasses

    unset = [dataclasses.replace(r, base_time=None) for r in collector.records()]
    fake = MagicMock()
    fake.records.return_value = unset
    with patch(f"{MGR}.async_download_history", AsyncMock(return_value=fake)):
        assert await mock_entry.runtime_data.async_sync() is False
    await hass.async_block_till_done()
    st = hass.states.get(_ent(hass, ("sensor", "history_status")))
    assert st.state == "error"
    assert "clock" in st.attributes["last_error"]
    assert isinstance(unset[0], Record)


async def test_concurrent_sync_is_skipped(ha_env, hass, mock_entry, frozen_now):
    import asyncio

    await _setup(hass, mock_entry)
    gate = asyncio.Event()

    async def slow(*_a, **_k):
        await gate.wait()
        raise DeviceUnavailable("x")

    with patch(f"{MGR}.async_download_history", slow):
        mgr = mock_entry.runtime_data
        t = hass.async_create_task(mgr.async_sync())
        await asyncio.sleep(0)
        assert await mgr.async_sync() is False  # second call returns immediately
        gate.set()
        assert await t is False


# ---- service / button --------------------------------------------------


async def test_sync_service_all_and_filtered(ha_env, hass, mock_entry):
    other = MockConfigEntry(
        domain=DOMAIN, unique_id="11:22:33:44:55:66", data={CONF_ADDRESS: "11:22:33:44:55:66"}
    )
    await _setup(hass, mock_entry)
    await _setup(hass, other)
    with patch(f"{MGR}.Wave2HistoryManager.async_sync", AsyncMock(return_value=True)) as sync:
        await hass.services.async_call(DOMAIN, "sync", {}, blocking=True)
        assert sync.await_count == 2
        sync.reset_mock()
        await hass.services.async_call(
            DOMAIN, "sync", {"address": ADDRESS.lower()}, blocking=True
        )
        assert sync.await_count == 1


async def test_button_press_triggers_sync(ha_env, hass, mock_entry):
    await _setup(hass, mock_entry)
    with patch(f"{MGR}.Wave2HistoryManager.async_sync", AsyncMock(return_value=True)) as sync:
        await hass.services.async_call(
            "button", "press", {"entity_id": _ent(hass, ("button", "history_sync"))}, blocking=True
        )
        sync.assert_awaited_once()
