"""Every topic a domain lists is one docker/redpanda/init.sh creates, and it creates no other."""
import itertools
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
INIT = (ROOT / "docker/redpanda/init.sh").read_text()


def var(name):
    m = re.search(rf'^{name}="(?:\$\{{[A-Z_0-9]+:-)?([^"}}]+)\}}?"', INIT, re.M)
    assert m, name
    return m.group(1)


def created():
    prefix = var("V3_PREFIX")
    venues = var("EXCHANGES").split()
    kinds = re.search(r"for kind in ([a-z ]+); do", INIT).group(1).split()
    market = {f"{prefix}.{k}.{v}" for v, k in itertools.product(venues, kinds)}
    return market | set(var("GOVERNANCE_TOPICS").split())


def listed():
    doc = yaml.safe_load((ROOT / "contracts/domains.yaml").read_text())
    return {t for d in doc["domains"].values() for t in d.get("topics", [])}


def test_every_listed_topic_is_created():
    assert listed() - created() == set()


def test_nothing_is_created_that_nothing_lists():
    assert created() - listed() == set()


def test_governance_domain_lists_the_two_governance_topics():
    doc = yaml.safe_load((ROOT / "contracts/domains.yaml").read_text())
    assert set(doc["domains"]["governance"]["topics"]) == {
        "k2.governance.query-usage",
        "k2.governance.openlineage",
    }
    assert len(created()) == 11
