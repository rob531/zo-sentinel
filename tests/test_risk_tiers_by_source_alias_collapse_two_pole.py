"""Two-pole test: /report/risk-tiers-by-source counts SERVERS, not listings (r11-167).

/mcp get_assessment, /s/{id}, the sitemap and /servers/ranked-by-risk resolve an alias
listing to its canonical server (app/identity.py). This report did not: on prod
(2026-12-25) its cells summed to 690,678 for 603,040 servers (87,638 alias listings,
16,896 of glama's 48,544), each counted under the listing's own tier.

Pole A (this branch): the alias "gl" (glama, CRITICAL; its server "gh" is github LOW)
is not counted; the server counts once, under its canonical source and tier. The
identity switch, a missing server_identity table and a failing alias read all fail open
to per-listing.
Pole B (origin/main): glama shows CRITICAL 1 and the cells sum to 4 for 3 servers -> FAIL.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import risk_tier_by_source_report_api as RT
from app.db import Base, get_session
from app import models as Mo

ROWS = [("gh", "github", "LOW"), ("gl", "glama", "CRITICAL"), ("z", "glama", "HIGH"), ("u", "glama", None),
        ("un", "pulsemcp", None)]
CANON = {"gh": "gh", "gl": "gh", "z": "z", "u": "u", "un": "u"}  # "un": an unassessed alias


def _client(S):
    def _override():
        d = S()
        try:
            yield d
        finally:
            d.close()
    app = FastAPI()
    app.include_router(RT.router)
    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def _seed(S, identity=True):
    with S() as s:
        for sid, src, tier in ROWS:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source=src, name=sid,
                                       url="https://" + sid, risk_tier=tier))
        if identity:
            for sid, canon in CANON.items():
                s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                        identity_class="merged" if canon == "gh" else "single",
                                        canonical_server_id=canon, rule="t"))
        s.commit()


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@pytest.fixture()
def S(monkeypatch):
    eng = _engine()
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    _seed(S)
    _wire(S, monkeypatch)
    return S


def _wire(S, monkeypatch):
    """Serve the cache straight from the real off-request compute on the test DB."""
    if hasattr(RT, "_ALIAS_MATRIX"):
        import app.db as D
        monkeypatch.setattr(D, "SessionLocal", S)
        monkeypatch.setattr(RT._ALIAS_MATRIX, "get", RT._compute_alias_matrix)


def _by_source(body):
    return {r["source"]: r["tier_counts"] for r in body}


def test_alias_listing_not_counted(S):
    r = _client(S).get("/report/risk-tiers-by-source")
    assert r.status_code == 200
    got = _by_source(r.json())
    assert got == {"github": {"LOW": 1}, "glama": {"HIGH": 1, "unassessed": 1}}, got


def test_cells_sum_to_servers_not_listings(S):
    body = _client(S).get("/report/risk-tiers-by-source").json()
    assert sum(sum(r["tier_counts"].values()) for r in body) == 3
    assert "pulsemcp" not in {r["source"] for r in body}, "unassessed (NULL tier) alias counted"


def test_identity_off_switch_restores_per_listing(S, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    got = _by_source(_client(S).get("/report/risk-tiers-by-source").json())
    assert got["glama"] == {"CRITICAL": 1, "HIGH": 1, "unassessed": 1}


def test_missing_identity_table_fails_open(monkeypatch):
    eng = _engine()
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.exec_driver_sql("DROP TABLE server_identity")
    S = sessionmaker(bind=eng)
    _seed(S, identity=False)
    _wire(S, monkeypatch)
    r = _client(S).get("/report/risk-tiers-by-source")
    assert r.status_code == 200
    assert _by_source(r.json())["glama"] == {"CRITICAL": 1, "HIGH": 1, "unassessed": 1}


def test_alias_read_error_fails_open_not_500(S, monkeypatch):
    if hasattr(RT, "_ALIAS_MATRIX"):
        def boom():
            raise RuntimeError("cache thread died")
        monkeypatch.setattr(RT._ALIAS_MATRIX, "get", boom)
    r = _client(S).get("/report/risk-tiers-by-source")
    assert r.status_code == 200
    assert _by_source(r.json())["glama"]["CRITICAL"] == 1


def test_stale_alias_count_never_goes_negative(S, monkeypatch):
    """A cached alias count larger than the live cell (rows deleted since) clamps to 0."""
    if hasattr(RT, "_ALIAS_MATRIX"):
        monkeypatch.setattr(RT._ALIAS_MATRIX, "get", lambda: {("CRITICAL", "glama"): 5, ("LOW", "github"): 1})
    got = _by_source(_client(S).get("/report/risk-tiers-by-source").json())
    assert all(v >= 0 for t in got.values() for v in t.values())
    assert "CRITICAL" not in got.get("glama", {}) and "github" not in got


def test_compute_reads_the_real_matrix_and_raises_on_error(S, monkeypatch):
    """The background compute itself (not a monkeypatched cache): it returns the alias
    (tier, source) matrix, and a failed read raises so BackgroundValue keeps its last
    good value instead of caching {} for the whole ttl."""
    if not hasattr(RT, "_compute_alias_matrix"):
        pytest.fail("no off-request alias read: listings are counted")
    import app.db as D
    monkeypatch.setattr(D, "SessionLocal", S)
    assert RT._compute_alias_matrix() == {("CRITICAL", "glama"): 1, (None, "pulsemcp"): 1}

    class _Broken:
        def __enter__(self):
            raise RuntimeError("db down")

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(D, "SessionLocal", lambda: _Broken())
    with pytest.raises(RuntimeError):
        RT._compute_alias_matrix()
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert RT._compute_alias_matrix() == {}
