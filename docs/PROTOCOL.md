# Airthings Wave 2 (Wave Radon) stored-history protocol

Observed on a Wave 2 running firmware `G-BLE-2.2.3`. Everything the integration
sends is read-only. Behaviour on other firmware or models is unverified.

Never write to the TI firmware-update service `f000ffc0-0451-4000-b000-000000000000`.

## 1. Transport

Service `b42e4a8e-ade7-11e4-89d3-123b93f75cba` (all UUIDs share this suffix):

| characteristic | properties | use |
|---|---|---|
| `b42e50d8-...` | write, indicate | control point (commands, status) |
| `b42e538a-...` | notify | record stream, one 230-byte notification per record |
| `b42e4dcc-...` | read | latest live values |

Enable notifications on **both** the stream and the control point before writing a
command. The device accepts one connection at a time.

## 2. Commands (written to the control point)

| purpose | request (hex) | response |
|---|---|---|
| get device clock | `74` | `74 00 01 00 00 00 <u32 LE unix time>`; all-FF or a value before 2016 means the clock is unset |
| get all records of dataset `d` | `01 01 00 00 <d> 00 00 00 00` | N record notifications, then control-point indication `01 00 <u16 N> 00 00` |
| get latest `p+1` records | `01 02 00 00 <d> <p lo> <p hi> 00 00` | the newest `p+1` records, oldest first, then `01 00 <u16 p+1> 00 00` |
| self check | `6d` | 30 bytes; bytes 2..5 = uptime in seconds (u32), bytes 26..27 = battery in mV (u16) |

There is also a "set clock" command (`73 <u32 LE unix time>`). This integration never
sends it.

Only dataset `0` exists. Other dataset ids answer with a control-point status whose
second byte is `01` and no records. Dataset 0 returns `01 00 <u16 N> 00 00` on success.

## 3. Record layout

230 bytes, little endian, one record per hour, 12 samples of 5 minutes each.

| offset | size | content |
|---|---|---|
| 0 | 12 x u8 | radon alpha-pulse counts per 5 min |
| 12 | 4 x u16 | counter (meaning unknown), counter (meaning unknown), radon 1-day average (Bq/m³), radon long-term average (Bq/m³) |
| 20 | 12 x u16 | temperature, `raw / 100 - 273.15` °C (centi-Kelvin) |
| 44 | 12 x u8 | relative humidity, `raw / 2` % |
| 56 | 144 | `0xFF` (unused channels) |
| 200 | 12 x u8 | light (scale unknown) |
| 212 | 4 | `00 00 00 20` (constant) |
| 216 | 2 | flags; `00 04` seen once, on the first record after the clock was set |
| 218 | u32 | base time (unix); `0xFFFFFFFF` on records written before the clock was set |
| 222 | 2 | `00 00` |
| 224 | u16 | battery, mV |
| 226 | 2 | `00 0b` |
| 228 | u16 | record index |

The radon 1-day and long-term averages in the newest record equal the values in the
live characteristic. Temperature was checked against Home Assistant's own recorded
readings to within 0.05 °F at several points.

## 4. Time model

The `base` field is the extrapolated start time of record 0, not the time of the
record that carries it:

```
record_start(i) = base + i * 3600       (UTC unix seconds)
sample k (0..11) = record_start(i) + k * 300
```

A record is only sent once complete, so the newest record ends at
`base + (i + 1) * 3600`. Hour boundaries are aligned to the moment the device clock
was set (for example `:24:57`), not to `:00`.

Records written before the clock was first set carry `0xFFFFFFFF`. They can be dated
with the same formula from the nearest later valid base.

If the device restarts, the clock becomes unset until it is set again; records before
the restart may then be offset by the length of the outage. This integration does not
correct for that.

## 5. Unknown or unverified

- Meaning of the two small counters at offset 12 and of the flag bytes at 216.
- Scale of the light values.
- How record indices behave when they wrap.
- The command that returns per-dataset information (start time, record counts).
- Other firmware versions and other Wave Radon variants.
