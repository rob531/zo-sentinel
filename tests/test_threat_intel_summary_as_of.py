"""r11-118: /servers/{id}/threat-intel-summary must not stamp its evidence 'fetched now'.

Prod 2026-12-24: OTX refs last fetched 2026-07-04, yet every response carried
fetched_at = the response time. fetched_at is now the evidence's as-of time (the older
feed's newest fetch), null when a feed was never fetched; served_at is the response time.
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import threat_intel_summary_api as T
from app.db import get_session
from app.models import Base, McpServerRegistry, ThreatIntelRef, VulnAdvisory, VulnLink

OTX_AT = datetime(2026, 7, 4, 0, 28, 24)
OSV_AT = datetime(2026, 12, 20, 9, 0, 0)


def _client(seed):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        s.add(McpServerRegistry(server_id="srv", name="Srv", url="https://github.com/o/srv"))
        s.add(McpServerRegistry(server_id="hit", name="Hit", url="https://github.com/o/hit"))
        seed(s)
        s.commit()

    def _override():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI()
    app.include_router(T.router)
    app.dependency_overrides[get_session] = _override
    return TestClient(app)


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(T, "_FEED_CACHE", {"at": None, "value": None}, raising=False)


def _both_feeds(s):
    s.add(ThreatIntelRef(indicator_type="cve", indicator_value="unrelated", pulse_id="p1",
                         source="otx", source_url="https://otx/p1", fetched_at=OTX_AT))
    s.add(VulnAdvisory(id="CVE-1", feed="osv", severity="HIGH", source_url="https://osv/1",
                       fetched_at=OSV_AT))
    s.add(VulnLink(advisory_id="CVE-1", server_id="hit", match_basis="repo_exact",
                   match_value="github.com/o/hit", match_confidence=1.0))


def _parse(s):
    return datetime.fromisoformat(s)


def test_fetched_at_is_the_stale_feed_not_now():
    j = _client(_both_feeds).get("/servers/srv/threat-intel-summary").json()
    assert j["overall_threat_level"] == "none"
    assert _parse(j["fetched_at"]) == OTX_AT.replace(tzinfo=timezone.utc), j
    assert _parse(j["feeds"]["threat_intel_refs"]["last_fetched_at"]) == OTX_AT.replace(tzinfo=timezone.utc)
    assert _parse(j["feeds"]["vuln_advisories"]["last_fetched_at"]) == OSV_AT.replace(tzinfo=timezone.utc)
    served = _parse(j["served_at"])
    assert abs(served - datetime.now(timezone.utc)) < timedelta(minutes=5)
    assert served - _parse(j["fetched_at"]) > timedelta(days=100)


def test_threat_level_unchanged_for_a_linked_server():
    j = _client(_both_feeds).get("/servers/hit/threat-intel-summary").json()
    assert j["overall_threat_level"] == "high"
    assert j["vuln_advisories"]["total"] == 1


@pytest.mark.parametrize("which", ["refs", "advisories", "both"])
def test_a_never_fetched_feed_gives_null_not_now(which):
    """`which` names the feed that has NO rows."""
    def seed(s):
        if which == "advisories":
            s.add(ThreatIntelRef(indicator_type="cve", indicator_value="x", pulse_id="p",
                                 source="otx", source_url="https://otx/p", fetched_at=OTX_AT))
        if which == "refs":
            s.add(VulnAdvisory(id="CVE-2", feed="osv", severity="LOW", source_url="https://osv/2",
                               fetched_at=OSV_AT))
    j = _client(seed).get("/servers/srv/threat-intel-summary").json()
    assert j["fetched_at"] is None, j
    assert j["served_at"]


def test_feed_times_are_cached_not_rescanned_per_call(monkeypatch):
    c = _client(_both_feeds)
    first = c.get("/servers/srv/threat-intel-summary").json()["fetched_at"]
    # A second call inside the TTL must reuse the cached feed times.
    monkeypatch.setattr(T, "func", None)  # any MAX query now would raise
    second = c.get("/servers/srv/threat-intel-summary").json()["fetched_at"]
    assert first == second
