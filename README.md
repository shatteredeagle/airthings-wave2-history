# Airthings Wave 2 History

A Home Assistant custom integration that downloads the **stored history** of an
Airthings Wave 2 (Wave Radon) over Bluetooth and imports it into Home Assistant's
long-term statistics, so gaps in the live sensors (dropped connections, restarts)
are filled with the device's own hourly data.

> **Unofficial.** Not affiliated with or endorsed by Airthings AS. "Airthings" and
> "Wave" are trademarks of their owner. See [How the protocol was found](#how-the-protocol-was-found).

## What it does

- Connects with Home Assistant's own Bluetooth stack (local adapter or ESPHome
  Bluetooth proxies). No cloud, no extra containers, no extra hardware.
- Sends only the **read-only "get all records"** request the Airthings app uses.
  It never writes the device clock, configuration or firmware.
- Imports hourly **temperature, humidity, radon 1-day average and radon long-term
  average** into
  - the statistics of the existing core `airthings_ble` sensors (so their
    statistics graphs fill in; values are converted into the unit those
    statistics are stored in, e.g. °F or pCi/L), and
  - its own statistics, `airthings_wave2_history:<mac>_<channel>`.
- Adds a **Sync history** button, an `airthings_wave2_history.sync` action, and
  diagnostic sensors (sync status, last sync, newest device record, rows written).
- Options: sync interval (default 6 h) and import mode (`both`, `entity`, `external`).

## Limits

- Home Assistant only accepts backfilled data as **statistics** (statistics graph
  cards, the graph in an entity's more-info dialog). The raw History state view
  is not changed.
- The newest ~2 hours are never imported; the recorder computes those itself.
- The Wave 2 accepts **one Bluetooth connection at a time**. A sync that overlaps
  a poll of the core Airthings integration can make its entities unavailable for
  one poll cycle. Sessions are short, jittered and retried, and default to once
  every 6 hours.
- Needs the device clock to be set (the Airthings app or the official integration
  does this when you first set the sensor up). Without a valid clock the records
  cannot be dated and the integration reports an error instead of guessing.
- Only dataset 0 (hourly environment records) exists on the firmware tested.
- Light and two small counters in each record are not decoded.

## Install

You need Home Assistant 2026.12 or newer, with the Bluetooth integration working
and your Wave 2 already set up (the core `airthings_ble` integration is optional
but recommended: its entities are what gets backfilled).

**Marketplace (Home Assistant 2026.11+):** Settings → Marketplace → ⋮ → *Add from
link* → `https://github.com/shatteredeagle/airthings-wave2-history` (adding a custom
repository needs a GitHub account connected in the Marketplace). Download, restart
Home Assistant.

**HACS (older versions):** add the repository as a custom repository of type
*Integration*, download, restart.

**Manual:** copy `custom_components/airthings_wave2_history` into your
`/config/custom_components/` and restart.

Then Settings → Devices & services: the Wave 2 should be discovered, or add
*Airthings Wave 2 History* and pick it.

## How it works

Each hourly record holds 12 five-minute samples. Record `i` starts at
`base + i × 3600 s`, where `base` is stored in the records. See
[docs/PROTOCOL.md](docs/PROTOCOL.md) for the layout, commands and caveats.

## How the protocol was found

The history protocol is not documented by Airthings. It was worked out by
inspecting the Bluetooth traffic of the author's own device and by reading how
the official Android app talks to it, for the purpose of interoperating with a
device the author owns. No Airthings code is included in this repository, only
the command bytes and record layout needed to talk to the sensor. Use it on your
own devices, at your own risk.

## Development

```
python -m venv .venv && .venv/bin/pip install -r requirements-test.txt
.venv/bin/python -m pytest tests -q
```

`custom_components/airthings_wave2_history/protocol.py` is pure Python (no Home
Assistant imports) and is tested against real captured records in
`tests/fixtures/`.

Other firmware versions or Wave Radon variants may behave differently. Issues with
debug logs (`custom_components.airthings_wave2_history: debug`) are welcome.

## Licence

MIT
