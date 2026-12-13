import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "airthings_wave2_history"))
import protocol as p  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "ds0_records.hex"
PACKETS = [bytes.fromhex(l) for l in FIX.read_text().split()]
T0 = datetime(2026, 12, 12, 1, 22, 17, tzinfo=timezone.utc)


def test_request_bytes():
    assert p.build_get_all_records(0).hex() == "010100000000000000"


def test_acp_status():
    s = p.parse_acp_status(bytes.fromhex("010028000000"))
    assert s.ok and s.record_count == 40


def test_all_records_decode():
    recs = p.parse_records(PACKETS)
    assert [r.index for r in recs] == list(range(40))
    assert all(len(r.temperature_c) == 12 for r in recs)


def test_matches_live_values_of_last_record():
    last = p.parse_records(PACKETS)[-1]
    # live characteristic at probe time: radon 1d=0x27, longterm=0x1c
    assert (last.radon_1day_bq, last.radon_longterm_bq) == (39, 28)
    assert 19.4 < last.temperature_c[-1] < 19.6


def test_temperature_calibrated_against_ha():
    recs = p.parse_records(PACKETS)
    f = lambda c: c * 9 / 5 + 32
    # (record, sample, HA degF) pairs taken from Home Assistant history
    for i, k, ha in [(0, 0, 63.644), (0, 4, 65.642), (0, 11, 66.506), (7, 11, 64.706),
                     (17, 11, 67.226), (21, 10, 66.65), (31, 9, 64.634)]:
        assert abs(f(recs[i].temperature_c[k]) - ha) < 0.05


def test_base_time_only_after_record_2():
    recs = p.parse_records(PACKETS)
    assert [r.base_time for r in recs[:3]] == [None, None, None]
    assert recs[3].base_time == 1797038697


def test_hourly_aggregation_splits_on_clock_hours():
    recs = p.parse_records(PACKETS)
    h = p.to_hourly(recs, T0)
    # t0 is 01:22:17 so first bucket (01:00) has samples 0..7 only
    assert h.temperature[0].start == T0.replace(minute=0, second=0)
    assert not h.temperature[0].complete
    assert all(s.complete for s in h.temperature[1:-1])
    assert h.temperature[0].min <= h.temperature[0].mean <= h.temperature[0].max


def test_t0_resolves_from_base_time():
    import importlib.util, types
    pkg = types.ModuleType("aw2"); pkg.__path__ = [str(Path(p.__file__).parent)]
    sys.modules["aw2"] = pkg
    sys.modules["aw2.protocol"] = p
    spec = importlib.util.spec_from_file_location("aw2.timeline", Path(p.__file__).parent / "timeline.py")
    tl = importlib.util.module_from_spec(spec); sys.modules["aw2.timeline"] = tl; spec.loader.exec_module(tl)
    recs = p.parse_records(PACKETS)
    now = datetime(2026, 12, 13, 18, 30, tzinfo=timezone.utc)
    assert tl.resolve_t0(recs, now) == datetime(2026, 12, 12, 1, 24, 57, tzinfo=timezone.utc)
    h = p.to_hourly(recs, tl.resolve_t0(recs, now))
    # sample grid is :24:57 + 5 min, so every inner clock hour gets 12 samples
    assert all(s.complete for s in h.temperature[1:-1])
