"""GET /verdict/{id}/detail answers an alias listing with its canonical, as /api/verdict does (r11-306).

The public 7-axis detail route read the requested listing's own score rows. An alias listing got
its own stale tier, or a 404 when only its canonical was scored, while GET /api/verdict/{id}
(#19582) answered with the canonical. Prod, read-only, 2026-12-27 (main a3519d97fc): 172 of 200
sampled alias listings differed from their canonical's detail, 59 of them where the canonical is
HIGH/CRITICAL. The held-back pool was already withheld (0/300) and stays so.

Pole A (fix): an alias answers with its canonical (requested_server_id = the alias), an unscored
alias of a scored canonical is no longer a 404, the answering id equals /api/verdict's; a pool alias
of a plain canonical and a hidden pool listing still serve no labels; a failed pool read answers as
the listing (never a 500); plain and missing listings are unchanged; IDENTITY_RESOLVE=0 restores
per-listing answers. Pole B (origin/main): alias serves its own LOW, unscored alias 404 -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import verdict_axis_detail_api as D
import verdict_breakdown_api as V

PAY = "MCP server for monospay - AI agent payments."
PLAIN = "Pay per tool call, non-custodial settlement."
CANON, ALIAS, BARE, POOL, POOL_ALIAS, SOLO = "a_canon", "b_alias", "f_bare_alias", "c_pool", "d_pool_alias", "e_solo"
UCANON, SCORED_ALIAS = "g_unscored_canon", "h_scored_alias"
MV = "v3.4_test"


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
        for axis in ("overall_risk", "maintainer_trust"):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=3,
                                   p_top=0.9, model_version=MV))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (BARE, CANON), (POOL_ALIAS, CANON),
                       (UCANON, UCANON), (SCORED_ALIAS, UCANON)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged", canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    app.include_router(D.router)
    app.include_router(V.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    return TestClient(app)


def _detail(client, sid, code=200):
    r = client.get(f"/verdict/{sid}/detail")
    assert r.status_code == code, (sid, r.status_code, r.text)
    return r.json()


def test_alias_answers_with_canonical(client):
    a = _detail(client, ALIAS)
    assert a["risk_tier"] == "CRITICAL" and a["axes"]["overall_risk"]["label"] == "CRITICAL"
    assert a["server_id"] == CANON and a.get("requested_server_id") == ALIAS


def test_unscored_alias_of_scored_canonical_is_not_404(client):
    a = _detail(client, BARE)
    assert a["risk_tier"] == "CRITICAL" and a["server_id"] == CANON and a.get("requested_server_id") == BARE


def test_answering_id_matches_api_verdict(client):
    for sid in (CANON, ALIAS, BARE, POOL, POOL_ALIAS, SOLO):
        d = _detail(client, sid)
        v = client.get(f"/api/verdict/{sid}").json()
        assert d["server_id"] == v["server_id"], sid


def test_pool_alias_of_plain_canonical_stays_withheld(client):
    p = _detail(client, POOL_ALIAS)
    assert p["server_id"] == POOL_ALIAS and p.get("requested_server_id") is None
    assert p["risk_tier"] is None and p["axes"] == {} and p["verdict"] is None


def test_hidden_pool_serves_no_labels(client):
    p = _detail(client, POOL)
    assert p["risk_tier"] is None and p["axes"] == {} and p["derived"]["published_overall_risk"] is None


def test_plain_and_missing_unchanged(client):
    s = _detail(client, SOLO)
    assert s["risk_tier"] == "LOW" and s["server_id"] == SOLO and s.get("requested_server_id") is None
    _detail(client, "nope", code=404)


def test_failed_pool_read_answers_as_listing(client, monkeypatch):
    import app.rating_view as RV
    def boom(*a, **k):
        raise RuntimeError("pool read failed")
    monkeypatch.setattr(RV, "_held_back_ids", boom)
    a = _detail(client, ALIAS)            # pool_safe_canonical fails safe: the listing itself
    assert a["server_id"] == ALIAS and a["risk_tier"] == "LOW"
    p = _detail(client, POOL_ALIAS)       # the name-keyed pool check still withholds it
    assert p["risk_tier"] is None and p["axes"] == {}


def test_kill_switch_restores_per_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    a = _detail(client, ALIAS)
    assert a["risk_tier"] == "LOW" and a["server_id"] == ALIAS


def test_alias_of_unscored_canonical_never_serves_own_stale_rows(client):
    # /api/verdict answers this alias as its unscored canonical (unassessed); this route's
    # listed-but-unscored answer is 404. The alias's own HIGH is never served (glide tie-break A).
    assert client.get(f"/api/verdict/{SCORED_ALIAS}").json()["published_overall_risk"] == "UNASSESSED"
    _detail(client, SCORED_ALIAS, code=404)
