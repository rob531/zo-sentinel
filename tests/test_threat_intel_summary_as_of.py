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
    monkeypatch.setattr(T, "_FEED_CACHE", {"bind": None, "at": None, "value": None}, raising=False)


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


def test_one_database_never_answers_for_another():
    """Argon A4: an empty engine's null must not be served for a seeded engine (no reset between)."""
    empty = _client(lambda s: None).get("/servers/srv/threat-intel-summary").json()
    assert empty["fetched_at"] is None
    seeded = _client(_both_feeds).get("/servers/srv/threat-intel-summary").json()
    assert _parse(seeded["fetched_at"]) == OTX_AT.replace(tzinfo=timezone.utc), seeded


class _Bind:
    pass


class _SlowDB:
    """Counts MAX reads; each read sleeps so concurrent callers overlap."""
    def __init__(self, bind, stamps, delay):
        self._bind, self._stamps, self._delay = bind, list(stamps), delay
        self.calls = 0
        self._lock = __import__("threading").Lock()

    def get_bind(self):
        return self._bind

    def execute(self, _stmt):
        import time as _t
        with self._lock:
            self.calls += 1
            v = self._stamps[min(self.calls - 1, len(self._stamps) - 1)]
        _t.sleep(self._delay)
        return type("R", (), {"scalar": staticmethod(lambda: v)})()


def test_cold_cache_is_single_flight_under_concurrency():
    """Argon A5: 6 concurrent cold callers must run ONE pair of MAX reads, not six."""
    import threading
    db = _SlowDB(_Bind(), [OTX_AT, OSV_AT], 0.2)
    barrier = threading.Barrier(6)
    out = []

    def go():
        barrier.wait()
        out.append(T._feed_as_of(db))

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert db.calls == 2, db.calls
    assert len(out) == 6 and all(o == out[0] for o in out)


def test_a_slow_older_read_never_overwrites_a_newer_one(monkeypatch):
    """Argon A6: refreshes are serialized and stamped at completion; the last write is the newest read."""
    import threading
    bind = _Bind()
    old = _SlowDB(bind, [datetime(2026, 1, 1)] * 2, 0.4)
    new = _SlowDB(bind, [datetime(2026, 12, 24)] * 2, 0.0)
    a = threading.Thread(target=lambda: T._feed_as_of(old))
    a.start()
    import time as _t
    _t.sleep(0.05)
    monkeypatch.setattr(T, "_FEED_TTL_SECONDS", 0.0)  # force B to refresh rather than reuse A's value
    b = threading.Thread(target=lambda: T._feed_as_of(new))
    b.start()
    a.join(); b.join()
    assert new.calls == 2  # B waited for A, then read
    assert T._FEED_CACHE["value"]["threat_intel_refs"].startswith("2026-12-24"), T._FEED_CACHE
