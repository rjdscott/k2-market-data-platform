"""scripts/k2-hostmem.py: parse, decide, the Alertmanager body and the exit code."""

import datetime
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("k2_hostmem", ROOT / "scripts" / "k2-hostmem.py")
hm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hm)

OLD = "2026-12-02T02:00:21+11:00 mem_used=31714 shmem=25590 avail=32342 swap_used=5"
NEW = OLD + " psi_full60=0.00"


def low(n):
    return [{"avail": 100.0}] * n


def test_parse_old_and_new():
    old, new = hm.parse_line(OLD), hm.parse_line(NEW)
    assert old["avail"] == 32342 and "psi_full60" not in old
    assert new["psi_full60"] == 0.0 and new["swap_used"] == 5


def test_sample_and_format_round_trip():
    meminfo = "MemTotal: 65536 kB\nMemAvailable: 32768 kB\nShmem: 2048 kB\nSwapTotal: 4096 kB\nSwapFree: 2048 kB\n"
    psi = "some avg10=1.00 avg60=2.00 avg300=0.00 total=1\nfull avg10=0.00 avg60=4.99 avg300=0.00 total=1\n"
    s = hm.sample(meminfo, psi)
    assert s == {"mem_used": 32, "shmem": 2, "avail": 32, "swap_used": 2, "psi_full60": 4.99}
    assert hm.parse_line(hm.format_line("t", s))["psi_full60"] == 4.99


def test_low_needs_five_lines():
    now = {"avail": 100.0}
    assert hm.decide(low(3), now) == []
    assert [a[0] for a in hm.decide(low(4), now)] == ["HostMemoryLow"]
    assert hm.decide([*low(3), {"avail": 9000.0}], now) == []  # a recovered line breaks the run
    assert hm.decide(low(4), {"avail": 8192.0}) == []  # not under the limit


def test_pressure_threshold():
    assert hm.decide([], {"avail": 99999.0, "psi_full60": 4.99}) == []
    got = hm.decide([], {"avail": 99999.0, "psi_full60": 5.0})
    assert [(a[0], a[1]) for a in got] == [("HostMemoryPressure", "critical")]


def test_post_body(monkeypatch):
    seen = {}

    def fake(req, timeout):
        seen.update(url=req.full_url, body=json.loads(req.data), timeout=timeout)
        return io.BytesIO()

    monkeypatch.setattr(hm.urllib.request, "urlopen", fake)
    now = datetime.datetime(2026, 12, 2, 2, 0, tzinfo=datetime.timezone.utc)
    hm.post([("HostMemoryLow", "warning", "s")], now)
    (alert,) = seen["body"]
    assert alert["labels"] == {"alertname": "HostMemoryLow", "severity": "warning", "component": "host"}
    assert alert["annotations"] == {"summary": "s", "runbook": hm.RUNBOOK}
    assert alert["endsAt"] == "2026-12-02T02:05:00+00:00"
    assert seen["timeout"] <= 10


def test_failed_post_exits_1_after_logging(monkeypatch, tmp_path):
    monkeypatch.setattr(hm.Path, "home", lambda: tmp_path)
    log = tmp_path / "k2-logs" / "host-mem.log"
    log.parent.mkdir()
    log.write_text("\n".join([OLD] * 4) + "\n")
    monkeypatch.setattr(hm, "LOW_MIB", 10**9)  # every line is low

    def down(*a, **k):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(hm.urllib.request, "urlopen", down)
    assert hm.main() == 1
    assert len(log.read_text().splitlines()) == 5


def test_torn_line_does_not_stop_the_run(monkeypatch, tmp_path):
    monkeypatch.setattr(hm.Path, "home", lambda: tmp_path)
    log = tmp_path / "k2-logs" / "host-mem.log"
    log.parent.mkdir()
    log.write_text(OLD + "\n2026-12-02T02:01:21+11:00 mem_used=3171\n\ngarbage\n")
    assert hm.parse_line("garbage") is None and hm.parse_line("t mem_used=1 ava") is None
    assert hm.main() == 0
    assert hm.parse_line(log.read_text().splitlines()[-1])["avail"] > 0


def test_runbook_exists():
    assert (ROOT / hm.RUNBOOK).is_file()
