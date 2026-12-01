#!/usr/bin/env python3
"""Host memory watch, run every minute by the k2-hostmem systemd user timer.

Prometheus runs inside the Docker Desktop VM and cannot see the host's memory, so this
appends one line to ~/k2-logs/host-mem.log and, while an alert holds, posts it straight to
Alertmanager. The log is the only state. docs/runbooks/docker-vm-oom-kill.md.
"""

import datetime
import json
import os
import sys
import urllib.request
from pathlib import Path

LOW_MIB = float(os.environ.get("K2_HOSTMEM_LOW_MIB", "8192"))
PSI_FULL60 = float(os.environ.get("K2_HOSTMEM_PSI_FULL60", "5.0"))
ALERTMANAGER_URL = os.environ.get("K2_ALERTMANAGER_URL", "http://127.0.0.1:9093/api/v2/alerts")
RUNBOOK = "docs/runbooks/docker-vm-oom-kill.md"
LOW_LINES = 5  # this line and the 4 before it


def sample(meminfo: str, pressure: str) -> dict:
    kib = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in meminfo.splitlines() if ":" in ln)}
    full = next(ln for ln in pressure.splitlines() if ln.startswith("full"))
    return {
        "mem_used": (kib["MemTotal"] - kib["MemAvailable"]) // 1024,
        "shmem": kib["Shmem"] // 1024,
        "avail": kib["MemAvailable"] // 1024,
        "swap_used": (kib["SwapTotal"] - kib["SwapFree"]) // 1024,
        "psi_full60": float(dict(f.split("=") for f in full.split()[1:])["avg60"]),
    }


def format_line(ts: str, s: dict) -> str:
    return f"{ts} mem_used={s['mem_used']} shmem={s['shmem']} avail={s['avail']} swap_used={s['swap_used']} psi_full60={s['psi_full60']:.2f}"


def parse_line(line: str) -> dict | None:
    """Old lines have no psi_full60; it is absent from the result. None for a line that does not
    parse (a torn write): raising here would stop every later run, the bad line never scrolling out."""
    try:
        ts, *fields = line.split()
        got = {"ts": ts, **{k: float(v) for k, v in (f.split("=") for f in fields)}}
    except ValueError:
        return None
    return got if "avail" in got else None


def decide(history: list[dict], now: dict) -> list[tuple[str, str, str]]:
    """(alertname, severity, summary) of each alert that holds, history being the earlier lines."""
    out = []
    recent = [*history[-(LOW_LINES - 1):], now]
    if len(recent) == LOW_LINES and all(r["avail"] < LOW_MIB for r in recent):
        out.append(("HostMemoryLow", "warning", f"Host available memory under {LOW_MIB:.0f} MiB for {LOW_LINES} minutes"))
    if now.get("psi_full60", 0.0) >= PSI_FULL60:
        out.append(("HostMemoryPressure", "critical", f"Host memory pressure: full avg60 is {now['psi_full60']:.2f} (limit {PSI_FULL60})"))
    return out


def post(alerts: list[tuple[str, str, str]], now: datetime.datetime) -> None:
    ends = (now + datetime.timedelta(minutes=5)).astimezone(datetime.timezone.utc).isoformat()
    body = [
        {
            "labels": {"alertname": n, "severity": sev, "component": "host"},
            "annotations": {"summary": summ, "runbook": RUNBOOK},
            "endsAt": ends,
        }
        for n, sev, summ in alerts
    ]
    req = urllib.request.Request(ALERTMANAGER_URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=5).close()


def main() -> int:
    log = Path.home() / "k2-logs" / "host-mem.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    lines = log.read_text().splitlines()[-(LOW_LINES - 1):] if log.exists() else []
    history = [p for p in map(parse_line, lines) if p]
    now = datetime.datetime.now().astimezone()
    s = sample(Path("/proc/meminfo").read_text(), Path("/proc/pressure/memory").read_text())
    with log.open("a") as f:
        f.write(format_line(now.isoformat(timespec="seconds"), s) + "\n")
    alerts = decide(history, s)
    if alerts:
        try:
            post(alerts, now)
        except OSError as e:  # URLError is an OSError; the VM, and Alertmanager with it, may be dead
            print(f"k2-hostmem: post failed: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
