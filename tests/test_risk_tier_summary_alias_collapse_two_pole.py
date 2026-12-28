"""Two-pole test: public /risk_tier_summary counts SERVERS, not listings (r11-172).

Its docstring says "the count is per registered server", and /report/risk-tiers-by-source
(r11-167, PR#18844) already collapses alias listings to their canonical server. This
summary did not: on prod (2026-12-25) its tiers summed to 692,446 for 604,805 servers
(87,641 alias listings, 2,308 of 22,994 CRITICAL).

Pole A (this branch): the alias "gl" (CRITICAL; its server "gh" is LOW) and the
unassessed alias "un" are not counted; the summary sums to the server count and equals
the per-source report collapsed over sources. Identity off, a missing server_identity
table and a failing alias read all fail open to per-listing.
Pole B (origin/main): CRITICAL 1 and a sum of 5 for 3 servers -> FAIL.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import risk_tier_by_source_report_api as RT
import risk_tier_summary_router as RS
from app.db import Base, get_session
from app import models as Mo

ROWS = [("gh", "github", "LOW"), ("gl", "glama", "CRITICAL"), ("z", "glama", "HIGH"), ("u", "glama", None),
        ("un", "pulsemcp", None)]
CANON = {"gh": "gh", "gl": "gh", "z": "z", "u": "u", "un": "u"}


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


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


def _client(S):
    def _override():
        d = S()
        try:
            yield d
        finally:
            d.close()
    app = FastAPI()
    app.include_router(RS.router)
    app.include_router(RT.router)
    app.dependency_overrides[get_session] = _override
    return TestClient(app)


def _wire(S, monkeypatch):
    import app.db as D
    monkeypatch.setattr(D, "SessionLocal", S)
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", RT._compute_alias_matrix)


@pytest.fixture()
def S(monkeypatch):
    eng = _engine()
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    _seed(S)
    _wire(S, monkeypatch)
    return S


def test_alias_listings_not_counted(S):
    body = _client(S).get("/risk_tier_summary").json()
    assert body == {"LOW": 1, "HIGH": 1, "unassessed": 1}, body
    assert "CRITICAL" not in body          # the alias's own tier, not its server's
    assert sum(body.values()) == 3         # 3 servers, 5 listings


def test_agrees_with_per_source_report(S):
    c = _client(S)
    summary = c.get("/risk_tier_summary").json()
    collapsed = {}
    for row in c.get("/report/risk-tiers-by-source").json():
        for t, n in row["tier_counts"].items():
            collapsed[t] = collapsed.get(t, 0) + n
    assert summary == collapsed


def test_identity_off_fails_open(S, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    body = _client(S).get("/risk_tier_summary").json()
    assert body == {"LOW": 1, "CRITICAL": 1, "HIGH": 1, "unassessed": 2}


def test_missing_identity_table_fails_open(monkeypatch):
    eng = _engine()
    Base.metadata.create_all(eng)
    Mo.ServerIdentity.__table__.drop(eng)
    S = sessionmaker(bind=eng)
    _seed(S, identity=False)
    _wire(S, monkeypatch)
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", lambda: {})  # compute raised; cache never filled
    body = _client(S).get("/risk_tier_summary").json()
    assert sum(body.values()) == 5


def test_failing_alias_read_fails_open(S, monkeypatch):
    def boom():
        raise RuntimeError("read failed")
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", boom)
    body = _client(S).get("/risk_tier_summary").json()
    assert sum(body.values()) == 5 and body["CRITICAL"] == 1


def test_stale_alias_count_clamps_and_drops_zero(S, monkeypatch):
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", lambda: {("CRITICAL", "glama"): 9, (None, "pulsemcp"): 1})
    body = _client(S).get("/risk_tier_summary").json()
    assert "CRITICAL" not in body and min(body.values()) > 0
    assert body == {"LOW": 1, "HIGH": 1, "unassessed": 1}
