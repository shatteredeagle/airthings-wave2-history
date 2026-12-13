"""Per-device sync manager: schedules sessions, imports statistics, keeps state."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    async_import_statistics,
    get_metadata,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import statistics_import as si
from .ble import DeviceUnavailable, async_download_history
from .const import (
    CONF_ADDRESS,
    CONF_IMPORT_MODE,
    CONF_SYNC_HOURS,
    CORE_DOMAIN,
    DEFAULT_IMPORT_MODE,
    DEFAULT_SYNC_HOURS,
    DOMAIN,
    JITTER_SECONDS,
    SIGNAL_UPDATE,
    STORE_VERSION,
)
from .protocol import to_hourly
from .timeline import ClockUnset, resolve_t0

_LOGGER = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_BUSY = "busy"
STATUS_ERROR = "error"
STATUS_NEVER = "never"


class Wave2HistoryManager:
    """Owns one config entry's schedule, lock, persisted state and imports."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS].upper()
        self._lock = asyncio.Lock()
        self._store: Store = Store(hass, STORE_VERSION, f"{DOMAIN}.{self.address.replace(':', '').lower()}")
        self.state: dict[str, Any] = {
            "last_sync": None,
            "last_status": STATUS_NEVER,
            "last_error": None,
            "records_total": 0,
            "records_last": 0,
            "last_record_time": None,
        }
        self.signal = SIGNAL_UPDATE.format(entry.entry_id)

    # ---- lifecycle -------------------------------------------------
    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self.state.update(stored)

    @callback
    def async_start(self):
        """Start periodic sync; returns the unsubscribe callable."""
        hours = self.entry.options.get(CONF_SYNC_HOURS, DEFAULT_SYNC_HOURS)
        unsub = async_track_time_interval(
            self.hass, self._scheduled, timedelta(hours=hours)
        )
        # first sync shortly after start (HA is busy booting), with jitter
        first = self.hass.loop.call_later(
            60 + random.uniform(0, JITTER_SECONDS),
            lambda: self.hass.async_create_task(self.async_sync(), eager_start=False),
        )

        def _cancel() -> None:
            unsub()
            first.cancel()

        return _cancel

    async def _scheduled(self, _now: datetime) -> None:
        await asyncio.sleep(random.uniform(0, JITTER_SECONDS))
        await self.async_sync()

    # ---- helpers ---------------------------------------------------
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, self.signal)

    def _core_entity_ids(self) -> dict[str, str | None]:
        """Find the core airthings_ble sensors for this device by unique_id."""
        ent_reg = er.async_get(self.hass)
        out: dict[str, str | None] = {}
        for ch in si.CHANNELS:
            out[ch.key] = None
            if ch.core_unique_suffix:
                out[ch.key] = ent_reg.async_get_entity_id(
                    "sensor", CORE_DOMAIN, f"{self.address}_{ch.core_unique_suffix}"
                )
        return out

    def device_name(self) -> str:
        """Name of the core airthings_ble device for this address (fallback: entry title)."""
        dev_reg = dr.async_get(self.hass)
        for core in self.hass.config_entries.async_entries(CORE_DOMAIN):
            if (core.unique_id or "").upper() != self.address:
                continue
            for dev in dr.async_entries_for_config_entry(dev_reg, core.entry_id):
                name = dev.name_by_user or dev.name
                if name:
                    return name
        return self.entry.title

    async def _existing_metadata(self, statistic_id: str) -> dict | None:
        meta = await get_instance(self.hass).async_add_executor_job(
            lambda: get_metadata(self.hass, statistic_ids={statistic_id})
        )
        return dict(meta[statistic_id][1]) if statistic_id in meta else None

    # ---- the sync --------------------------------------------------
    async def async_sync(self) -> bool:
        """Run one download+import. Returns True on success."""
        if self._lock.locked():
            _LOGGER.debug("Sync already running for %s", self.address)
            return False
        async with self._lock:
            now = dt_util.utcnow()
            try:
                collector = await async_download_history(self.hass, self.address)
            except DeviceUnavailable as err:
                self.state.update(last_status=STATUS_BUSY, last_error=str(err))
                _LOGGER.debug("Wave 2 %s not available: %s", self.address, err)
                self._notify()
                return False
            except Exception as err:  # noqa: BLE001
                self.state.update(last_status=STATUS_ERROR, last_error=repr(err))
                _LOGGER.exception("Unexpected error syncing %s", self.address)
                self._notify()
                return False

            records = collector.records()
            if not records:
                self.state.update(last_status=STATUS_ERROR, last_error="device returned no records")
                self._notify()
                return False

            try:
                t0 = resolve_t0(records, now)
            except ClockUnset as err:
                self.state.update(last_status=STATUS_ERROR, last_error=f"device clock unusable: {err}")
                _LOGGER.warning("Wave 2 %s: %s", self.address, err)
                self._notify()
                return False
            series = to_hourly(records, t0)
            mode = self.entry.options.get(CONF_IMPORT_MODE, DEFAULT_IMPORT_MODE)
            jobs = si.build_plan(series, self.address, now, mode, self._core_entity_ids())
            name = self.device_name()
            imported = 0
            for job in jobs:
                data = [
                    {"start": r["start"], "mean": r["mean"], "min": r["min"], "max": r["max"]}
                    for r in job["rows"]
                ]
                if job["kind"] == "external":
                    async_add_external_statistics(self.hass, si.external_metadata(job, name), data)
                else:
                    existing = await self._existing_metadata(job["statistic_id"])
                    meta = si.entity_metadata(job, existing)
                    ch = job["channel"]
                    converted = si.convert_rows(
                        data, ch.unit, meta.get("unit_of_measurement"), meta.get("unit_class")
                    )
                    if converted is None:
                        _LOGGER.warning(
                            "Skipping %s: cannot convert %s to %s",
                            job["statistic_id"], ch.unit, meta.get("unit_of_measurement"),
                        )
                        continue
                    data = converted
                    async_import_statistics(self.hass, meta, data)
                imported += len(data)

            last_end = t0 + timedelta(seconds=(records[-1].index + 1) * 3600)
            self.state.update(
                last_sync=now.isoformat(),
                last_status=STATUS_OK,
                last_error=None,
                records_last=len(records),
                records_total=int(self.state.get("records_total", 0)) + imported,
                last_record_time=last_end.astimezone(UTC).isoformat(),
            )
            await self._store.async_save(self.state)
            _LOGGER.info(
                "Wave 2 %s: %d records, %d statistic rows imported (%s)",
                self.address, len(records), imported, mode,
            )
            self._notify()
            return True
