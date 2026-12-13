"""Button: sync now."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .manager import Wave2HistoryManager
from .sensor import device_info


class SyncButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Sync history"

    def __init__(self, mgr: Wave2HistoryManager) -> None:
        self._mgr = mgr
        self._attr_unique_id = f"{mgr.address}_history_sync"
        self._attr_device_info = device_info(mgr)

    async def async_press(self) -> None:
        await self._mgr.async_sync()


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([SyncButton(entry.runtime_data)])
