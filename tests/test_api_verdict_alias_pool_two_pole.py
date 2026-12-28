"""/api/verdict/{id}, /api/servers and /api/top answer per server, never a hidden pool label (r11-259).

These are the signed-in /app SPA's routes (app/static/app.html). They read the requested listing's
own score rows: an alias listing served its own stale rows instead of its canonical's, and a
held-back (agent-payments) pool listing served the pre-recalibration labels the public page and
/servers/{id}/verdict (#19579) withhold.

Pole A (fix): an alias answers with its canonical (pool_safe_canonical); a hidden pool listing
serves status "withheld" with no axes and no tier; a pool alias of a non-pool canonical stays
withheld; list hits answer from the canonical and mask pool rows; the default browse and /api/top
hold one row per server; IDENTITY_RESOLVE=0 restores per-listing answers. Pole B (origin/main):
alias serves its own LOW, pool serves HIGH with axes, browse lists alias rows -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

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
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def test_alias_verdict_answers_with_canonical(client):
    j = client.get(f"/api/verdict/{ALIAS}").json()
    assert j["published_overall_risk"] == "CRITICAL" and j["axes"]["overall_risk"]["label"] == "CRITICAL"
    assert j["server_id"] == CANON and j["requested_server_id"] == ALIAS


def test_hidden_pool_verdict_serves_no_labels(client):
    j = client.get(f"/api/verdict/{POOL}").json()
    assert j["tier_withheld"] is True and j["status"] == "withheld"
    assert j["axes"] == {} and j["published_overall_risk"] is None and j["model_overall_risk"] is None


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    j = client.get(f"/api/verdict/{POOL_ALIAS}").json()
    assert j["server_id"] == POOL_ALIAS and j["tier_withheld"] is True and j["axes"] == {}


def test_plain_verdict_unchanged(client):
    j = client.get(f"/api/verdict/{SOLO}").json()
    assert j["published_overall_risk"] == "LOW" and j["tier_withheld"] is False
    assert j["requested_server_id"] is None and j["status"] == "scored"
    assert client.get("/api/verdict/nope").status_code == 404


def test_search_hits_answer_canonical_and_mask_pool(client):
    hits = {h["server_id"]: h for h in client.get("/api/servers?q=_").json()["servers"]}
    assert hits[ALIAS]["published_overall_risk"] == "CRITICAL"
    assert hits[POOL]["published_overall_risk"] is None and hits[POOL]["tier_withheld"] is True
    assert hits[POOL_ALIAS]["published_overall_risk"] is None
    assert hits[SOLO]["published_overall_risk"] == "LOW"


def test_browse_and_top_one_row_per_server(client):
    ids = [h["server_id"] for h in client.get("/api/servers").json()["servers"]]
    assert ids == [CANON, POOL, SOLO]
    assert [h["server_id"] for h in client.get("/api/top?risk=CRITICAL").json()["servers"]] == [CANON]
    assert client.get("/api/top?risk=HIGH").json()["servers"] == []


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert client.get(f"/api/verdict/{ALIAS}").json()["published_overall_risk"] == "LOW"
    assert len(client.get("/api/servers").json()["servers"]) == 5
