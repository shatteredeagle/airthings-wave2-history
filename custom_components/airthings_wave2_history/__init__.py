"""Airthings Wave 2 History: backfill the sensor's stored history into HA statistics."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_ADDRESS, DOMAIN
from .manager import Wave2HistoryManager

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = ["sensor", "button"]

type Wave2ConfigEntry = ConfigEntry[Wave2HistoryManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the sync service once."""

    async def _handle_sync(call: ServiceCall) -> None:
        wanted = (call.data.get("address") or "").upper()
        for entry in hass.config_entries.async_entries(DOMAIN):
            mgr = getattr(entry, "runtime_data", None)
            if mgr is None:
                continue
            if wanted and entry.data[CONF_ADDRESS].upper() != wanted:
                continue
            await mgr.async_sync()

    hass.services.async_register(DOMAIN, "sync", _handle_sync)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: Wave2ConfigEntry) -> bool:
    manager = Wave2HistoryManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(manager.async_start())
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: Wave2ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: Wave2ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
