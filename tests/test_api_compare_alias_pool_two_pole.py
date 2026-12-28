"""/api/compare answers each id as /api/verdict/{id} does, never a hidden pool label (r11-302).

The signed-in /app SPA's side-by-side view (app/static/app.html viewCompare) reads GET
/api/compare. It read each requested listing's own score rows: an alias listing served its own
stale rows instead of its canonical's, and a held-back (agent-payments) pool listing served the
pre-recalibration labels that /api/verdict/{id} (#19582), /servers/{id}/verdict (#19579) and the
public page withhold.

Pole A (fix): an alias column answers with its canonical (requested_server_id = the alias); a
hidden pool column is status "withheld" with no axes and no tier; a pool alias of a non-pool
canonical stays withheld; every column equals /api/verdict/{id} for the same id; a plain listing
is unchanged; IDENTITY_RESOLVE=0 restores per-listing answers. Pole B (origin/main): alias serves
its own LOW, pool serves HIGH with axes -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import server_compare_api as C
import verdict_breakdown_api as V

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
CANON, ALIAS, POOL, POOL_ALIAS, SOLO = "a_canon", "b_alias", "c_pool", "d_pool_alias", "e_solo"
MV = "v3.4_test"


@pytest.fixture
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid, desc, label in ((CANON, PLAIN, "CRITICAL"), (ALIAS, PLAIN, "LOW"), (POOL, PAY, "HIGH"),
                             (POOL_ALIAS, PAY, "HIGH"), (SOLO, PLAIN, "LOW")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=label, scan_count=1))
        for axis in ("overall_risk", "maintainer_trust"):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=3,
                                   p_top=0.9, model_version=MV))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (POOL_ALIAS, CANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(C.router)
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _cols(client, *ids):
    r = client.get("/api/compare?ids=" + ",".join(ids))
    assert r.status_code == 200, r.text
    return r.json()["servers"]


def test_alias_column_answers_with_canonical(client):
    a, s = _cols(client, ALIAS, SOLO)
    assert a["published_overall_risk"] == "CRITICAL" and a["axes"]["overall_risk"]["label"] == "CRITICAL"
    assert a["server_id"] == CANON and a["requested_server_id"] == ALIAS
    assert s["requested_server_id"] is None


def test_hidden_pool_column_serves_no_labels(client):
    p, _ = _cols(client, POOL, SOLO)
    assert p["tier_withheld"] is True and p["status"] == "withheld"
    assert p["axes"] == {} and p["published_overall_risk"] is None and p["model_overall_risk"] is None


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    p, _ = _cols(client, POOL_ALIAS, CANON)
    assert p["server_id"] == POOL_ALIAS and p["requested_server_id"] is None
    assert p["tier_withheld"] is True and p["axes"] == {}


def test_every_column_matches_api_verdict(client):
    ids = [CANON, ALIAS, POOL, POOL_ALIAS, SOLO]
    for col, sid in zip(_cols(client, *ids), ids):
        v = client.get(f"/api/verdict/{sid}").json()
        assert col["published_overall_risk"] == v["published_overall_risk"], sid
        assert col["server_id"] == v["server_id"] and col["tier_withheld"] == v["tier_withheld"], sid
        assert set(col["axes"]) == set(v["axes"]), sid


def test_plain_and_missing_unchanged(client):
    s, m = _cols(client, SOLO, "nope")
    assert s["published_overall_risk"] == "LOW" and s["status"] == "scored" and not s.get("tier_withheld")
    assert m["found"] is False and m["status"] == "not_found"


def test_failed_pool_read_withholds(client, monkeypatch):
    import app.rating_view as RV
    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    for c in _cols(client, SOLO, CANON):
        assert c["tier_withheld"] is True and c["published_overall_risk"] is None


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    a, _ = _cols(client, ALIAS, SOLO)
    assert a["published_overall_risk"] == "LOW" and a["server_id"] == ALIAS
