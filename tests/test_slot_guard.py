"""The one-container-job guards count every running container not named k2-* as another job, and
refuse to start while one runs. So every container of the stack's default set is named k2-*, whatever
the compose project: k2-api, which compose named <project>-k2-api-1, made `make demo` moment (d) refuse
on a stack whose project is not k2-* (fresh install of v3.0.0-beta.3, 2026-12-02)."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
GUARDS = ("scripts/lib/run-path-lib.sh", "scripts/verify/oneshot-slots.sh", "scripts/verify/dbt-wrapper.sh",
          "scripts/verify/key-rotation.sh", "scripts/verify/usage-listener.sh")


def test_every_default_service_is_named_k2_whatever_the_project() -> None:
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    unnamed = [n for n, s in services.items() if not s.get("profiles") and not str(s.get("container_name", "")).startswith("k2-")]
    assert not unnamed, f"named by compose after the project, so a guard takes them for another job: {unnamed}"


def test_each_guard_takes_what_is_not_named_k2_for_another_job() -> None:
    rule = re.compile(r"docker ps --format '\{\{\.Names\}\}' \| grep (-E )?-v '\^k2-'")
    assert all(rule.search((ROOT / g).read_text()) for g in GUARDS), "a guard changed its rule: check this test's premise"
