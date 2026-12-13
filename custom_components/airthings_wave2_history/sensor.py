"""Diagnostic sensors: last sync, status, rows imported."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .manager import Wave2HistoryManager


def device_info(mgr: Wave2HistoryManager) -> DeviceInfo:
    return DeviceInfo(
        connections={(CONNECTION_BLUETOOTH, mgr.address.lower()), (CONNECTION_BLUETOOTH, mgr.address)},
        identifiers={(DOMAIN, mgr.address)},
        name=f"{mgr.device_name()} history",
    )


class _Base(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, mgr: Wave2HistoryManager, key: str, name: str) -> None:
        self._mgr = mgr
        self._attr_unique_id = f"{mgr.address}_history_{key}"
        self._attr_name = name
        self._attr_device_info = device_info(mgr)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._mgr.signal, self._refresh)
        )

    @callback
    def _refresh(self) -> None:
        self.async_write_ha_state()


class LastSync(_Base):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, mgr) -> None:
        super().__init__(mgr, "last_sync", "Last sync")

    @property
    def native_value(self) -> datetime | None:
        raw = self._mgr.state.get("last_sync")
        return dt_util.parse_datetime(raw) if raw else None


class SyncStatus(_Base):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["never", "ok", "busy", "error"]

    def __init__(self, mgr) -> None:
        super().__init__(mgr, "status", "Sync status")

    @property
    def native_value(self) -> str:
        return self._mgr.state.get("last_status", "never")

    @property
    def extra_state_attributes(self) -> dict:
        err = self._mgr.state.get("last_error")
        return {"last_error": err} if err else {}


class RowsImported(_Base):
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    def __init__(self, mgr) -> None:
        super().__init__(mgr, "rows", "Rows written")

    @property
    def native_value(self) -> int:
        return int(self._mgr.state.get("records_total", 0))


class LastRecordTime(_Base):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, mgr) -> None:
        super().__init__(mgr, "last_record", "Newest record")

    @property
    def native_value(self) -> datetime | None:
        raw = self._mgr.state.get("last_record_time")
        return dt_util.parse_datetime(raw) if raw else None


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    mgr: Wave2HistoryManager = entry.runtime_data
    async_add_entities([LastSync(mgr), SyncStatus(mgr), RowsImported(mgr), LastRecordTime(mgr)])
