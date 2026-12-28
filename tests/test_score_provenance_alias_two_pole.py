"""GET /api/scores/provenance answers an alias listing with its canonical, as /api/verdict does (r11-327).

The public provenance route read the requested listing's own score rows. An alias listing got its
own (stale) tier and model list, or an empty answer when only its canonical was scored, while
GET /api/verdict/{id} (#19582) answered with the canonical. Same class as #20093 (/api/compare)
and #20094 (/verdict/{id}/detail). The held-back pool was already withheld and stays so.

Pole A (fix): an alias answers with its canonical (requested_server_id = the alias), an unscored
alias of a scored canonical gets the canonical's tier, the answering id equals /api/verdict's; a pool
alias of a plain canonical and a hidden pool listing still serve no tier; a failed pool read answers
as the listing (never a 500); plain and missing listings are unchanged; IDENTITY_RESOLVE=0 restores
per-listing answers; an alias of an unscored canonical never serves its own rows.
Pole B (origin/main): alias serves its own LOW, unscored alias serves no tier -> RED.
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
from services.active.score_provenance_lineage.router import router as P

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
CANON, ALIAS, BARE, POOL, POOL_ALIAS, SOLO = "a_canon", "b_alias", "f_bare_alias", "c_pool", "d_pool_alias", "e_solo"
UCANON, SCORED_ALIAS = "g_unscored_canon", "h_scored_alias"
MV, MV_OLD = "v3.4_test", "v3.0_alias_only"


@pytest.fixture
def client(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid, desc, label in ((CANON, PLAIN, "CRITICAL"), (ALIAS, PLAIN, "LOW"), (BARE, PLAIN, None),
                             (POOL, PAY, "HIGH"), (POOL_ALIAS, PAY, "HIGH"), (SOLO, PLAIN, "LOW"),
                             (UCANON, PLAIN, None), (SCORED_ALIAS, PLAIN, "HIGH")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=label, scan_count=1))
        if label is None:
            continue   # listed, never scored: only its canonical has rows
        mv = MV_OLD if sid in (ALIAS, SCORED_ALIAS) else MV
        for axis in ("overall_risk", "maintainer_trust"):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=3,
                                   p_top=0.9, model_version=mv))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (BARE, CANON), (POOL_ALIAS, CANON),
                       (UCANON, UCANON), (SCORED_ALIAS, UCANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(P)
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _prov(client, sid, code=200):
    r = client.get("/api/scores/provenance", params={"server_id": sid})
    assert r.status_code == code, (sid, r.status_code, r.text)
    return r.json()


def test_alias_answers_with_canonical(client):
    a = _prov(client, ALIAS)
    assert a["risk_tier"] == "CRITICAL" and a["server_id"] == CANON and a.get("requested_server_id") == ALIAS
    assert [m["model_version"] for m in a["models"]] == [MV]   # the alias's own v3.0 rows are not listed


def test_unscored_alias_of_scored_canonical_gets_canonical_tier(client):
    a = _prov(client, BARE)
    assert a["risk_tier"] == "CRITICAL" and a["server_id"] == CANON and a.get("requested_server_id") == BARE


def test_answering_id_matches_api_verdict(client):
    for sid in (CANON, ALIAS, BARE, POOL, POOL_ALIAS, SOLO):
        d = _prov(client, sid)
        v = client.get(f"/api/verdict/{sid}").json()
        assert d["server_id"] == v["server_id"], sid


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    p = _prov(client, POOL_ALIAS)
    assert p["server_id"] == POOL_ALIAS and p.get("requested_server_id") is None
    assert p["risk_tier"] is None and p["models"] == [] and p["under_recalibration"] is True


def test_hidden_pool_serves_no_tier(client):
    p = _prov(client, POOL)
    assert p["risk_tier"] is None and p["models"] == [] and p["under_recalibration"] is True


def test_plain_and_missing_unchanged(client):
    s = _prov(client, SOLO)
    assert s["risk_tier"] == "LOW" and s["server_id"] == SOLO and s.get("requested_server_id") is None
    _prov(client, "nope", code=404)


def test_failed_pool_read_answers_as_listing(client, monkeypatch):
    import app.rating_view as RV
    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    a = _prov(client, ALIAS)              # pool_safe_canonical fails safe: the listing itself
    assert a["server_id"] == ALIAS and a["risk_tier"] == "LOW"
    p = _prov(client, POOL_ALIAS)         # the name-keyed pool check still withholds it
    assert p["risk_tier"] is None and p["models"] == []


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    a = _prov(client, ALIAS)
    assert a["risk_tier"] == "LOW" and a["server_id"] == ALIAS


def test_alias_of_unscored_canonical_never_serves_own_rows(client):
    a = _prov(client, SCORED_ALIAS)
    assert a["server_id"] == UCANON and a["requested_server_id"] == SCORED_ALIAS
    assert a["risk_tier"] is None and a["models"] == []   # its own HIGH / v3.0 rows are never served
