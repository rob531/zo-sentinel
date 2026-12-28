"""/api/servers?risk=X reaches every listing PUBLISHED at X, not only those holding a row labelled X
(r11-272).

The risk prefilter matched `overall_risk.label == X`. Two listing classes publish a tier they hold
no row of: trust_gate caps a trusted publisher's HIGH/CRITICAL to CAP_TIER (MEDIUM), and a listing
named in a security report publishes REPORTED_TIER (CRITICAL) over any label. On prod (2026-12-27)
878 trust-capped MEDIUM listings and 396 report-named CRITICAL listings could never be fetched by
the /app Explore risk filter, and /api/top?risk=CRITICAL offered none of the 396.

Pole A (fix): both classes are reachable; an untrusted HIGH-only listing still stays out of MEDIUM
(the published-tier post-filter keeps the precision); /api/top CRITICAL lists the report-named one.
Pole B (origin/main): the capped and report-named listings are unreachable -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

import trust_gating_override as T
import verdict_breakdown_api as V

T0 = datetime(2026, 12, 1)
REP_URL = "https://github.com/evil-org/bad-mcp"


@pytest.fixture
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset({"rep1"}))
    monkeypatch.setattr(T, "reported", lambda url: (
        {"kind": "report", "source": "test", "date": "2026-12-01"} if url == REP_URL else None))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    listings = [
        # (server_id, url, overall_risk, maintainer_trust)
        ("cap1", "https://github.com/microsoft/some-mcp", "HIGH", "UNKNOWN"),      # org cap -> MEDIUM
        ("cap2", "https://example.org/x", "CRITICAL", "ESTABLISHED"),             # maint cap -> MEDIUM
        ("unt1", "https://example.net/y", "HIGH", "UNKNOWN"),                     # stays HIGH
        ("med1", "https://example.com/m", "MEDIUM", "UNKNOWN"),                   # plain MEDIUM
        ("rep1", REP_URL, "LOW", "UNKNOWN"),                                      # report -> CRITICAL
        ("crit1", "https://example.com/c", "CRITICAL", "UNKNOWN"),                # plain CRITICAL
    ]
    n = 0
    for sid, url, risk, maint in listings:
        db.add(McpServerRegistry(server_id=sid, name=f"server {sid}", registry_source="x",
                                 url=url, scan_count=1))
        for axis, label in (("overall_risk", risk), ("maintainer_trust", maint)):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=1,
                                   p_top=0.9, model_version="v3.4_test", scored_at=T0))
    db.commit()
    app = FastAPI()
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _tier(client, risk):
    j = client.get(f"/api/servers?risk={risk}&limit=50").json()
    assert all(h["published_overall_risk"] == risk for h in j["servers"]), j
    return {h["server_id"] for h in j["servers"]}


def test_trust_capped_listings_reach_medium(client):
    assert _tier(client, "MEDIUM") == {"cap1", "cap2", "med1"}


def test_report_named_listing_reaches_critical(client):
    assert _tier(client, "CRITICAL") == {"rep1", "crit1"}


def test_untrusted_high_stays_high_and_reported_leaves_low(client):
    assert _tier(client, "HIGH") == {"unt1"}
    assert _tier(client, "LOW") == set()


def test_top_critical_offers_report_named_listing(client):
    j = client.get("/api/top?risk=CRITICAL&limit=24").json()
    ids = [h["server_id"] for h in j["servers"]]
    assert set(ids) == {"rep1", "crit1"}, j


def test_top_critical_report_named_do_not_crowd_out_model_critical(client, monkeypatch):
    many = {f"rep{i:02d}" for i in range(2, 40)} | {"rep1"}
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset(many))
    monkeypatch.setattr(T, "reported", lambda url: (
        {"kind": "report", "source": "test", "date": "2026-12-01"}
        if url == REP_URL or "/rep" in (url or "") else None))
    db = client.app.dependency_overrides[get_session]()
    for i, sid in enumerate(sorted(many - {"rep1"})):
        db.add(McpServerRegistry(server_id=sid, name=f"server {sid}", registry_source="x",
                                 url=f"https://github.com/evil-org/{sid}", scan_count=1))
        db.add(McpLlmAxisScore(id=1000 + i, server_id=sid, axis_name="overall_risk", label="LOW",
                               label_index=0, p_top=0.9, model_version="v3.4_test", scored_at=T0))
    db.commit()
    ids = [h["server_id"] for h in client.get("/api/top?risk=CRITICAL&limit=4").json()["servers"]]
    assert len(ids) == 4 and "crit1" in ids, ids


def test_no_reported_ids_is_safe(client, monkeypatch):
    monkeypatch.setattr(T, "reported_server_ids", lambda: frozenset())
    assert _tier(client, "CRITICAL") == {"crit1"}
    j = client.get("/api/top?risk=CRITICAL&limit=24").json()
    assert {h["server_id"] for h in j["servers"]} == {"crit1"}
