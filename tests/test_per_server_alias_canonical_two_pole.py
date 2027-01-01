"""Per-server JSON routes answer an alias listing with its canonical's one assessment.

Prod 2026-12-26 (r11-214, unauth): /s/{alias} 301s to the canonical, the badge and the MCP
get_assessment tool serve the canonical's assessment (app/identity.py: "every public surface
resolves a server_id through here before it reads an assessment"). But /verdict_summary/{id},
/entity/{id}, /servers/{id}/scoring-consistency and /servers/{id}/risk_axes read the alias row
itself: 10 of 13 sampled aliases served a tier that contradicts the canonical's (a CRITICAL
canonical served as unassessed through its alias).

Pole A (fix): the alias serves the canonical's tier and axes, with server_id = canonical and
requested_server_id = the alias; a non-alias is unchanged; IDENTITY_RESOLVE=0 fails open to the
id itself; an unknown id is still 404. Pole B (origin/main): the alias serves its own unscored
row -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

import entity_detail_view
import scoring_consistency_audit_api
import server_risk_axes_api
import verdict_summary_api

CANON, ALIAS, SOLO = "canon_gh", "alias_glama", "solo_npm"
MV = "v3.4_4971edc314ed"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    rows = [(CANON, "github", "https://github.com/o/tool", "CRITICAL"),
            (ALIAS, "glama", "https://glama.ai/mcp/servers/tool", "unassessed"),
            (SOLO, "npm", "https://github.com/p/solo", "MEDIUM")]
    for sid, src, url, tier in rows:
        db.add(McpServerRegistry(server_id=sid, name=sid, description="file tools", registry_source=src,
                                 url=url, risk_tier=tier, confidence=0.9))
    n = 0
    for sid, tier in ((CANON, "CRITICAL"), (SOLO, "MEDIUM")):
        for ax, lab in (("overall_risk", tier), ("auth_strength", "WEAK")):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version=MV, label=lab,
                                   label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                                   escalated=False, scored_at=datetime(2026, 12, 20)))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (SOLO, SOLO)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged" if canon == CANON else "single",
                              canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    for m in (verdict_summary_api, entity_detail_view, scoring_consistency_audit_api, server_risk_axes_api):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _all(c, sid):
    out = {}
    for k, path in (("vs", "/verdict_summary/{}"), ("en", "/entity/{}"),
                    ("sc", "/servers/{}/scoring-consistency"), ("ra", "/servers/{}/risk_axes")):
        r = c.get(path.format(sid))
        assert r.status_code == 200, (path, r.text)
        out[k] = r.json()
    return out


def test_alias_serves_canonical_assessment(client):
    a = _all(client, ALIAS)
    assert a["vs"]["risk_tier"] == "CRITICAL" and a["vs"]["axes"]["overall_risk"]["label"] == "CRITICAL"
    assert a["en"]["risk_tier"] == "CRITICAL" and a["en"]["status"] == "assessed" and a["en"]["axes"]
    assert a["sc"]["derived_risk_tier"] == 4 and a["sc"]["status"] == "assessed"
    assert a["ra"]["axes"]["overall_risk"]["label"] == "CRITICAL"
    assert a["vs"]["server_id"] == a["en"]["server_id"] == a["sc"]["server_id"] == CANON
    for k in ("vs", "en", "sc"):
        assert a[k]["requested_server_id"] == ALIAS, k
    assert set(a["ra"]) == {"axes", "unauth_access", "model_overall_risk", "server_id",
                            "requested_server_id"}   # risk_axes shape is pinned


def test_alias_matches_canonical_exactly(client):
    a, c = _all(client, ALIAS), _all(client, CANON)
    for k in ("vs", "en", "sc", "ra"):
        drop = {"requested_server_id", "meta"}
        assert {x: v for x, v in a[k].items() if x not in drop} == \
               {x: v for x, v in c[k].items() if x not in drop}, k


def test_non_alias_unchanged(client):
    for sid, tier in ((CANON, "CRITICAL"), (SOLO, "MEDIUM")):
        s = _all(client, sid)
        assert s["vs"]["risk_tier"] == tier and s["en"]["risk_tier"] == tier
        assert s["vs"]["server_id"] == sid and s["en"]["server_id"] == sid
        assert "requested_server_id" not in s["vs"] and s["en"]["requested_server_id"] is None
        assert s["sc"]["requested_server_id"] is None


def test_identity_off_fails_open_to_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    a = _all(client, ALIAS)
    assert a["vs"]["risk_tier"] == "unassessed" and a["vs"]["server_id"] == ALIAS
    assert a["en"]["status"] == "unassessed" and a["ra"]["axes"] == {}
    assert "requested_server_id" not in a["vs"]


def test_unknown_id_still_404(client):
    for path in ("/verdict_summary/nope", "/entity/nope", "/servers/nope/scoring-consistency",
                 "/servers/nope/risk_axes"):
        assert client.get(path).status_code == 404, path


def test_alias_of_held_back_canonical_stays_withheld(client):
    """The held-back pool rule (#18847) still applies when reached through an alias."""
    db = client.app.dependency_overrides[get_session]()
    db.add(McpServerRegistry(server_id="pool_canon", name="pool_canon", description="pay-per-call x402 tools",
                             registry_source="npm", url="https://github.com/o/paytool", risk_tier="CRITICAL"))
    db.add(McpServerRegistry(server_id="pool_alias", name="pool_alias", description="mirror",
                             registry_source="glama", url="https://glama.ai/mcp/servers/paytool", risk_tier="LOW"))
    db.add(McpLlmAxisScore(id=900, server_id="pool_canon", axis_name="overall_risk", model_version=MV,
                           label="CRITICAL", label_index=1, p_top=0.7, escalated=False,
                           scored_at=datetime(2026, 12, 20)))
    for sid in ("pool_canon", "pool_alias"):
        db.add(ServerIdentity(server_id=sid, base_key="kp", identity_key="kp", identity_class="merged",
                              canonical_server_id="pool_canon", rule="test"))
    db.commit()
    a = _all(client, "pool_alias")
    assert a["vs"]["risk_tier"] is None and a["vs"]["tier_withheld"] is True   # never the alias's LOW
    assert a["en"]["status"] == "under_recalibration" and a["en"]["risk_tier"] is None
    assert a["ra"]["axes"] == {}


def test_identity_row_to_missing_canonical_fails_open(client):
    db = client.app.dependency_overrides[get_session]()
    db.add(McpServerRegistry(server_id="orphan", name="orphan", registry_source="glama",
                             url="https://glama.ai/mcp/servers/orphan", risk_tier="MEDIUM"))
    db.add(ServerIdentity(server_id="orphan", base_key="kg", identity_key="kg", identity_class="merged",
                          canonical_server_id="ghost_gone", rule="test"))
    db.commit()
    a = _all(client, "orphan")
    assert a["vs"]["risk_tier"] == "MEDIUM" and a["vs"]["server_id"] == "orphan"
    assert a["en"]["server_id"] == "orphan" and a["en"]["requested_server_id"] is None
