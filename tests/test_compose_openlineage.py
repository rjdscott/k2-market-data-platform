"""The OpenLineage provider's compose settings (B1-L2; phase-001-interfaces.md, "Lineage", I-4): the four
Airflow services get namespace `k2` and the file transport, append false, under the spool; only
airflow-scheduler mounts volume k2-openlineage, read-write, at the spool, since LocalExecutor runs every
task there; no other service sees a lineage setting or the volume. The image makes the spool's events/
group 0 writable (docker/airflow/Dockerfile), since a new named volume takes the image's directory and
the scheduler runs as the host uid with group 0: without it, every emit would fail, logged only.
"""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]
AIRFLOW = ("airflow-migrate", "airflow-api-server", "airflow-scheduler", "airflow-dag-processor")
SPOOL = "/var/lib/k2/openlineage"
TRANSPORT = {"type": "file", "log_file_path": f"{SPOOL}/events/airflow", "append": False}


def env(service: str) -> dict:
    value = SERVICES[service].get("environment") or {}
    return value if isinstance(value, dict) else dict(e.split("=", 1) for e in value)


def mounts(service: str) -> list[tuple[str, str, bool]]:
    """(source, target, read-only) of each volume entry, short or long syntax."""
    out = []
    for v in SERVICES[service].get("volumes") or []:
        if isinstance(v, dict):
            out.append((str(v.get("source")), v["target"], bool(v.get("read_only"))))
        else:
            parts = v.split(":")
            out.append((parts[0], parts[1], len(parts) > 2 and "ro" in parts[2].split(",")))
    return out


def test_the_four_airflow_services_get_the_namespace_and_the_file_transport():
    for service in AIRFLOW:
        e = env(service)
        assert e["AIRFLOW__OPENLINEAGE__NAMESPACE"] == "k2", service
        assert json.loads(e["AIRFLOW__OPENLINEAGE__TRANSPORT"]) == TRANSPORT, service


def test_no_other_service_has_a_lineage_setting():
    for service in set(SERVICES) - set(AIRFLOW):
        assert not [k for k in env(service) if "OPENLINEAGE" in k.upper()], service


def test_only_the_scheduler_mounts_the_spool_read_write_and_the_transport_writes_inside_it():
    assert "k2-openlineage" in COMPOSE["volumes"]
    held = {s: m for s in SERVICES for m in mounts(s) if m[0] == "k2-openlineage" or m[1].startswith(SPOOL)}
    assert held == {"airflow-scheduler": ("k2-openlineage", SPOOL, False)}
    assert TRANSPORT["log_file_path"].startswith(SPOOL + "/events/")


def test_the_image_makes_the_spool_events_directory_group_zero_writable():
    """A new volume copies the image's directory, owner and mode: events/ must exist there, group 0
    (the scheduler's group) writable, or the provider's first event already fails."""
    text = (ROOT / "docker/airflow/Dockerfile").read_text()
    run = next((r for r in re.split(r"\n(?=RUN |USER |COPY |FROM )", text) if f"{SPOOL}/events" in r), "")
    assert run.startswith("RUN ") and f"mkdir -p {SPOOL}/events" in run, run
    assert f"chown -R airflow:0 {SPOOL}" in run and f"chmod -R 775 {SPOOL}" in run, run
    before = text[:text.index(run)]
    assert before.rfind("USER root") > before.rfind("USER airflow"), "the RUN must be as root"
