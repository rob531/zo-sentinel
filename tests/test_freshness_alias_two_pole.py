"""GET /api/servers/{id}/freshness answers an alias listing with its canonical, as /api/verdict does (r11-334).

The freshness route read the requested listing's own score rows. An alias listing got the age of
its own stale rows, or UNKNOWN when only its canonical was scored, while GET /api/verdict/{id}
(#19582) answered with the canonical. On prod (main 9a36ddb6) 181/200 sampled alias listings
differed, 111 of them UNKNOWN. is_fresh() is the gate keyed/badge surfaces consume, so it follows.
Same class as #20093, #20094, #20251.

Pole A (fix): an alias answers with its canonical's freshness (requested_server_id = the alias); an
unscored alias of a scored canonical is FRESH, not UNKNOWN; the answering id equals /api/verdict's;
a pool alias of a plain canonical answers as itself; plain and never-scored listings are unchanged;
IDENTITY_RESOLVE=0 restores per-listing answers; an armed allowlist ignores an off-allowlist newer
row, and an unarmed one is unchanged.
Pole B (origin/main): alias reports its own STALE row, unscored alias reports UNKNOWN -> RED.
"""
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import freshness_metadata_api as F
import verdict_breakdown_api as V

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
CANON, ALIAS, BARE, POOL_ALIAS, SOLO, NEVER = "a_canon", "b_alias", "c_bare_alias", "d_pool_alias", "e_solo", "f_never"
MV, MV_OLD, MV_OFF = "v3.4_test", "v3.0_alias_only", "v9_experimental"
NOW = datetime.utcnow()


@pytest.fixture
def db(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FRESHNESS_SLA_DAYS", "7")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    rows = {  # listing -> [(model_version, age_days)]
        CANON: [(MV, 1), (MV_OFF, 0)],    # served v3.4 yesterday; an off-allowlist probe today
        ALIAS: [(MV_OLD, 60)],            # the alias's own stale rows
        BARE: [],                         # listed, never scored: only its canonical has rows
        POOL_ALIAS: [(MV_OLD, 60)],
        SOLO: [(MV, 40)],
        NEVER: [],
    }
    n = 0
    for sid, scored in rows.items():
        desc = PAY if sid == POOL_ALIAS else PLAIN
        s.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                url="https://example.com/" + sid, risk_tier="LOW" if scored else None,
                                scan_count=1))
        for mv, age in scored:
            for axis in ("overall_risk", "maintainer_trust"):
                n += 1
                s.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label="LOW", label_index=0,
                                      p_top=0.9, model_version=mv, scored_at=NOW - timedelta(days=age)))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (BARE, CANON), (POOL_ALIAS, CANON),
                       ("orphan_alias", CANON)):
        s.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                             identity_class="merged", canonical_server_id=canon, rule="test"))
    s.commit()
    return s


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(F.router)
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _fr(client, sid):
    r = client.get(f"/api/servers/{sid}/freshness")
    assert r.status_code == 200, (sid, r.status_code, r.text)
    return r.json()


def test_alias_answers_with_canonical_freshness(client):
    a = _fr(client, ALIAS)
    assert a["server_id"] == CANON and a.get("requested_server_id") == ALIAS
    assert a["sla_status"] == "FRESH"        # not the alias's own 60-day-old STALE row


def test_unscored_alias_of_scored_canonical_is_not_unknown(client, db):
    b = _fr(client, BARE)
    assert b["sla_status"] == "FRESH" and b["server_id"] == CANON and b["last_scored_at"] is not None
    assert F.is_fresh(db, BARE) is True      # the badge gate follows the served answer


def test_answering_id_matches_api_verdict(client):
    for sid in (CANON, ALIAS, BARE, POOL_ALIAS, SOLO):
        f = _fr(client, sid)
        v = client.get(f"/api/verdict/{sid}").json()
        assert f["server_id"] == v["server_id"], sid
        if sid != POOL_ALIAS:   # verdict withholds a pool listing (no model_version); out of scope here
            assert f["model_version"] == v["model_version"], sid


def test_pool_alias_of_plain_canonical_answers_as_itself(client):
    p = _fr(client, POOL_ALIAS)
    assert p["server_id"] == POOL_ALIAS and "requested_server_id" not in p
    assert p["sla_status"] == "STALE"


def test_plain_and_never_scored_unchanged(client):
    s = _fr(client, SOLO)
    assert s["server_id"] == SOLO and "requested_server_id" not in s and s["sla_status"] == "STALE"
    u = _fr(client, NEVER)
    assert u["sla_status"] == "UNKNOWN" and u["last_scored_at"] is None and "requested_server_id" not in u
    o = _fr(client, "orphan_alias")          # identity row, no registry row: verdict answers as itself
    assert o["server_id"] == "orphan_alias" and o["sla_status"] == "UNKNOWN"
    u = _fr(client, "not-listed-anywhere")
    assert u["sla_status"] == "UNKNOWN" and u["server_id"] == "not-listed-anywhere"


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    a = _fr(client, ALIAS)
    assert a["server_id"] == ALIAS and a["sla_status"] == "STALE" and "requested_server_id" not in a
    assert _fr(client, BARE)["sla_status"] == "UNKNOWN"


def test_armed_allowlist_ignores_off_allowlist_row(client, monkeypatch):
    unarmed = _fr(client, CANON)
    assert unarmed["model_version"] == MV_OFF            # unarmed: byte-for-byte the newest row
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", f"{MV},{MV_OLD}")
    armed = _fr(client, CANON)
    assert armed["model_version"] == MV and armed["sla_status"] == "FRESH"
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", MV_OLD)
    assert _fr(client, CANON)["sla_status"] == "UNKNOWN"  # nothing on the list -> fail closed
