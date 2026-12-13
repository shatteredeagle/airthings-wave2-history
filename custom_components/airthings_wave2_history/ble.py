"""One short BLE session that downloads the stored history."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .const import CONNECT_ATTEMPTS, SESSION_TIMEOUT
from .protocol import (
    ACP_UUID,
    ASR_UUID,
    HistoryCollector,
    build_get_all_records,
)

_LOGGER = logging.getLogger(__name__)


class DeviceUnavailable(Exception):
    """The device is not reachable right now (busy, out of range, no slot)."""


async def async_download_history(
    hass: HomeAssistant, address: str, dataset_id: int = 0
) -> HistoryCollector:
    """Connect, request all records of ``dataset_id`` and return the collector.

    Only the read-only getAllRecords request the Airthings app uses is sent.
    The connection is always closed again so the core integration can poll.
    """
    device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if device is None:
        raise DeviceUnavailable("device not seen by any Bluetooth adapter or proxy")

    def _resolve():
        return bluetooth.async_ble_device_from_address(hass, address, True)

    try:
        client = await establish_connection(
            BleakClientWithServiceCache,
            device,
            address,
            max_attempts=CONNECT_ATTEMPTS,
            ble_device_callback=_resolve,
        )
    except Exception as err:  # bleak/retry-connector raise many types
        raise DeviceUnavailable(f"connect failed: {err!r}") from err

    collector = HistoryCollector()
    done = asyncio.Event()

    def _on_record(_char, data: bytearray) -> None:
        collector.feed_record(bytes(data))
        if collector.done:
            done.set()

    def _on_status(_char, data: bytearray) -> None:
        collector.feed_status(bytes(data))
        if collector.done:
            done.set()

    try:
        async with asyncio.timeout(SESSION_TIMEOUT):
            await client.start_notify(ASR_UUID, _on_record)
            await client.start_notify(ACP_UUID, _on_status)
            await client.write_gatt_char(ACP_UUID, build_get_all_records(dataset_id), response=True)
            await done.wait()
    except TimeoutError as err:
        if not collector.packets:
            raise DeviceUnavailable("no records received before timeout") from err
        _LOGGER.debug("Timed out with %d records (partial)", len(collector.packets))
    except (BleakError, OSError) as err:
        # link dropped / device busy mid-transfer: retry on the next sync
        raise DeviceUnavailable(f"transfer failed: {err!r}") from err
    finally:
        for uuid in (ASR_UUID, ACP_UUID):
            try:
                async with asyncio.timeout(2):
                    await client.stop_notify(uuid)
            except Exception:  # noqa: BLE001 - best effort
                pass
        with contextlib.suppress(Exception):
            await client.disconnect()
    return collector
