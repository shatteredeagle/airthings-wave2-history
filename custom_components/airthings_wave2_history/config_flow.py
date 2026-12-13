"""Config flow: Bluetooth discovery + manual pick."""

from __future__ import annotations

import re
from typing import Any

try:  # core 2026.9+ ships probatio; voluptuous alias still works for customs
    import voluptuous as vol
except ImportError:  # pragma: no cover
    import probatio as vol  # type: ignore[no-redef]

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback

from .const import (
    AIRTHINGS_MANUFACTURER_ID,
    CONF_ADDRESS,
    CONF_IMPORT_MODE,
    CONF_SYNC_HOURS,
    DEFAULT_IMPORT_MODE,
    DEFAULT_SYNC_HOURS,
    DOMAIN,
    IMPORT_BOTH,
    IMPORT_ENTITY,
    IMPORT_EXTERNAL,
)
from .protocol import SERVICE_UUID

_MAC = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def _is_wave2(info: BluetoothServiceInfoBleak) -> bool:
    return SERVICE_UUID in (u.lower() for u in info.service_uuids) or (
        AIRTHINGS_MANUFACTURER_ID in info.manufacturer_data
        and SERVICE_UUID in (u.lower() for u in info.service_uuids)
    )


class Wave2HistoryConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovery: BluetoothServiceInfoBleak | None = None

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()
        self._discovery = discovery_info
        self.context["title_placeholders"] = {"name": discovery_info.name or discovery_info.address}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._discovery is not None
        if user_input is not None:
            return self.async_create_entry(
                title=self._discovery.name or self._discovery.address,
                data={CONF_ADDRESS: self._discovery.address.upper()},
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": self._discovery.name or self._discovery.address},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        found = {
            i.address.upper(): f"{i.name} ({i.address})"
            for i in async_discovered_service_info(self.hass, connectable=True)
            if _is_wave2(i)
        }
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            if not _MAC.match(address):
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=found.get(address, address), data={CONF_ADDRESS: address}
                )
        schema = (
            vol.Schema({vol.Required(CONF_ADDRESS): vol.In(found)})
            if found
            else vol.Schema({vol.Required(CONF_ADDRESS): str})
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return Wave2HistoryOptionsFlow()


class Wave2HistoryOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SYNC_HOURS, default=opts.get(CONF_SYNC_HOURS, DEFAULT_SYNC_HOURS)
                ): vol.All(int, vol.Range(min=1, max=48)),
                vol.Required(
                    CONF_IMPORT_MODE, default=opts.get(CONF_IMPORT_MODE, DEFAULT_IMPORT_MODE)
                ): vol.In([IMPORT_BOTH, IMPORT_ENTITY, IMPORT_EXTERNAL]),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
