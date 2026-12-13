"""Config and options flow tests."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.data_entry_flow import FlowResultType

from custom_components.airthings_wave2_history.const import (
    CONF_ADDRESS,
    CONF_IMPORT_MODE,
    CONF_SYNC_HOURS,
    DOMAIN,
    IMPORT_EXTERNAL,
)
from custom_components.airthings_wave2_history.protocol import SERVICE_UUID

from .conftest import ADDRESS

SETUP = "custom_components.airthings_wave2_history.async_setup_entry"
DISCOVERED = "custom_components.airthings_wave2_history.config_flow.async_discovered_service_info"


@pytest.fixture(autouse=True)
def _deps(ha_env):
    """Entries created by a flow are set up for real; satisfy their dependencies."""


def _info(address: str = ADDRESS, name: str = "Airthings Wave 2") -> BluetoothServiceInfoBleak:
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData

    device = BLEDevice(address, name, {})
    adv = AdvertisementData(
        local_name=name,
        manufacturer_data={820: b"\x01\x02\x03\x04\x05\x06"},
        service_data={},
        service_uuids=[SERVICE_UUID],
        rssi=-60,
        tx_power=None,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak.from_device_and_advertisement_data(
        device, adv, "local", 0.0, True
    )


async def test_bluetooth_discovery(ha_env, hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=_info()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert result["title"] == "Airthings Wave 2"


async def test_bluetooth_discovery_duplicate_aborts(ha_env, hass, mock_entry):
    mock_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=_info()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_step_with_discovered_device(ha_env, hass):
    with patch(DISCOVERED, return_value=[_info()]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"
        with patch(SETUP, return_value=True):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_ADDRESS: ADDRESS}
            )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS}
    assert ADDRESS in result["title"]


async def test_user_step_manual_address_normalised(ha_env, hass):
    with patch(DISCOVERED, return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        with patch(SETUP, return_value=True):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_ADDRESS: " aa:bb:cc:dd:ee:ff "}
            )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ADDRESS: ADDRESS}


async def test_user_step_invalid_mac(ha_env, hass):
    with patch(DISCOVERED, return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: "not-a-mac"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ADDRESS: "invalid_address"}


async def test_user_step_duplicate_aborts(ha_env, hass, mock_entry):
    mock_entry.add_to_hass(hass)
    with patch(DISCOVERED, return_value=[]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS.lower()}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow(ha_env, hass, mock_entry):
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SYNC_HOURS: 12, CONF_IMPORT_MODE: IMPORT_EXTERNAL}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert mock_entry.options == {CONF_SYNC_HOURS: 12, CONF_IMPORT_MODE: IMPORT_EXTERNAL}


async def test_options_flow_rejects_out_of_range(ha_env, hass, mock_entry):
    from homeassistant.data_entry_flow import InvalidData

    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SYNC_HOURS: 0, CONF_IMPORT_MODE: IMPORT_EXTERNAL}
        )
