"""ble.async_download_history with a fake bleak client (no real Bluetooth)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.exc import BleakError

from custom_components.airthings_wave2_history import ble
from custom_components.airthings_wave2_history.protocol import ACP_UUID, ASR_UUID

from .conftest import ADDRESS, FIXTURE

BLE = "custom_components.airthings_wave2_history.ble"


class FakeClient:
    def __init__(self, packets=None, status="010028000000", fail_on=None):
        self.cbs = {}
        self.packets = packets or []
        self.status = status
        self.fail_on = fail_on
        self.disconnect = AsyncMock()
        self.stop_notify = AsyncMock()
        self.writes = []

    async def start_notify(self, uuid, cb):
        if self.fail_on == "start_notify":
            raise BleakError("gone")
        self.cbs[uuid] = cb

    async def write_gatt_char(self, uuid, data, response=False):
        self.writes.append((uuid, bytes(data), response))
        for p in self.packets:
            self.cbs[ASR_UUID](None, bytearray(p))
        if self.status:
            self.cbs[ACP_UUID](None, bytearray.fromhex(self.status))


def _packets():
    return [bytes.fromhex(x) for x in FIXTURE.read_text().split()]


async def test_download_ok(hass):
    client = FakeClient(_packets())
    with (
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=MagicMock()),
        patch(f"{BLE}.establish_connection", AsyncMock(return_value=client)),
    ):
        col = await ble.async_download_history(hass, ADDRESS)
    assert col.ok and len(col.records()) == 40
    assert client.writes == [(ACP_UUID, bytes.fromhex("010100000000000000"), True)]
    client.disconnect.assert_awaited_once()


async def test_device_not_seen(hass):
    with (
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=None),
        pytest.raises(ble.DeviceUnavailable),
    ):
        await ble.async_download_history(hass, ADDRESS)


async def test_connect_failure(hass):
    with (
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=MagicMock()),
        patch(f"{BLE}.establish_connection", AsyncMock(side_effect=BleakError("no slots"))),
        pytest.raises(ble.DeviceUnavailable),
    ):
        await ble.async_download_history(hass, ADDRESS)


async def test_bleak_error_mid_transfer_is_unavailable(hass):
    client = FakeClient(fail_on="start_notify")
    with (
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=MagicMock()),
        patch(f"{BLE}.establish_connection", AsyncMock(return_value=client)),
        pytest.raises(ble.DeviceUnavailable),
    ):
        await ble.async_download_history(hass, ADDRESS)
    client.disconnect.assert_awaited_once()


async def test_timeout_without_records_is_unavailable(hass):
    client = FakeClient(status=None)
    with (
        patch(f"{BLE}.SESSION_TIMEOUT", 0.05),
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=MagicMock()),
        patch(f"{BLE}.establish_connection", AsyncMock(return_value=client)),
        pytest.raises(ble.DeviceUnavailable),
    ):
        await ble.async_download_history(hass, ADDRESS)
    client.disconnect.assert_awaited_once()


async def test_timeout_with_partial_records_returns_them(hass):
    client = FakeClient(_packets()[:10], status=None)
    with (
        patch(f"{BLE}.SESSION_TIMEOUT", 0.05),
        patch(f"{BLE}.bluetooth.async_ble_device_from_address", return_value=MagicMock()),
        patch(f"{BLE}.establish_connection", AsyncMock(return_value=client)),
    ):
        col = await ble.async_download_history(hass, ADDRESS)
    assert len(col.records()) == 10 and not col.ok
