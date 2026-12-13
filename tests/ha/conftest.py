"""Fixtures for the Home Assistant level tests."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.airthings_wave2_history.const import CONF_ADDRESS, DOMAIN
from custom_components.airthings_wave2_history.protocol import HistoryCollector

ADDRESS = "AA:BB:CC:DD:EE:FF"
SLUG = "aabbccddeeff"
T0 = datetime(2026, 12, 12, 1, 22, 17, tzinfo=UTC)
NOW = datetime(2026, 12, 13, 18, 0, 0, tzinfo=UTC)
FIXTURE = Path(__file__).parents[1] / "fixtures" / "ds0_records.hex"


@pytest.fixture
def collector() -> HistoryCollector:
    """A collector fed from the captured fixture (40 records, status ok)."""
    col = HistoryCollector()
    for line in FIXTURE.read_text().split():
        col.feed_record(bytes.fromhex(line))
    col.feed_status(bytes.fromhex("010028000000"))
    assert col.ok
    return col


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, unique_id=ADDRESS, data={CONF_ADDRESS: ADDRESS}, title="Wave 2"
    )


@pytest.fixture
def no_timers():
    """Stop the manager's delayed first sync from firing during tests."""
    with patch(
        "custom_components.airthings_wave2_history.manager.Wave2HistoryManager.async_start",
        return_value=lambda: None,
    ):
        yield


@pytest.fixture
def bluetooth_deps(hass):
    """Mark the manifest dependencies as set up (no real Bluetooth stack in tests)."""
    for comp in ("bluetooth", "bluetooth_adapters", "usb"):
        hass.config.components.add(comp)


@pytest.fixture
def ha_env(recorder_mock, hass, enable_custom_integrations, bluetooth_deps, no_timers):
    """Recorder + fake Bluetooth deps; must be requested before ``hass``."""
