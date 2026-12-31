"""Per-server SCORE routes read an alias listing's canonical rows (r11-218).

Sibling of #19491 (r11-214: /verdict_summary, /entity, scoring-consistency, risk_axes). On prod
2026-12-26 (unauth, read-only) all 13 sampled alias ids were answered from the alias row's own
scores while /s/{alias} 301s to the canonical: /servers/{id}/axis-scores-summary and
/axis-scores/summary/{id} returned no axes (or the alias's own, non-served rows),
/servers/{id}/scoring-status said overall_scored=false, /export/{id} 404'd, and the history routes
/axis-scores/servers/{id} and /servers/{id}/scoring-timeline were empty, for a scored canonical.

Pole A (fix): an alias answers exactly as its canonical; a non-alias is unchanged;
IDENTITY_RESOLVE=0 and an identity row pointing at a missing canonical fail open to the id
itself; an unknown id keeps its old answer. Pole B (origin/main): the alias reads its own rows -> RED.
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

import axis_scores_query_api
import scoring_timeline_api
import server_axis_scores_summary_router
import server_scoring_status_api
import verdict_export_router
from clerk_m2m_auth import get_principal

CANON, ALIAS, SOLO, OWN = "canon_gh", "alias_glama", "solo_npm", "alias_own"
MV = "v3.4_4971edc314ed"
VOLATILE = {"fetched_at", "served_at", "generated_at", "requested_server_id"}

ROUTES = {
    "ass": "/servers/{}/axis-scores-summary",
    "asum": "/axis-scores/summary/{}",
    "ahist": "/axis-scores/servers/{}",
    "tl": "/servers/{}/scoring-timeline",
    "ss": "/servers/{}/scoring-status",
    "csv": "/export/{}",
    "csv_auth": "/api/export/server/{}.csv",
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for sid, src, tier in ((CANON, "github", "CRITICAL"), (ALIAS, "glama", "unassessed"),
                           (SOLO, "npm", "MEDIUM"), (OWN, "smithery", "LOW")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description="file tools", registry_source=src,
                                 url="https://example.com/" + sid, risk_tier=tier, scan_count=1))
    n = 0
    # OWN is an alias that carries its own stale, non-served LOW rows: still the canonical answers.
    for sid, tier, day in ((CANON, "CRITICAL", 20), (SOLO, "MEDIUM", 20), (OWN, "LOW", 10)):
        for ax, lab in (("overall_risk", tier), ("auth_strength", "WEAK")):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version=MV, label=lab,
                                   label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                                   escalated=False, scored_at=datetime(2026, 12, day)))
    for sid, canon in ((CANON, CANON), (ALIAS, CANON), (OWN, CANON), (SOLO, SOLO)):
        db.add(ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                              identity_class="merged" if canon == CANON else "single",
                              canonical_server_id=canon, rule="test"))
    db.commit()
    app = FastAPI()
    for m in (server_axis_scores_summary_router, axis_scores_query_api, scoring_timeline_api,
              server_scoring_status_api, verdict_export_router):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: None
    return TestClient(app)


def _norm(v):
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if k not in VOLATILE and k != "server_id"}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


def _get(c, k, sid):
    r = c.get(ROUTES[k].format(sid))
    if k.startswith("csv"):
        return r.status_code, r.text
    return r.status_code, (_norm(r.json()) if r.status_code == 200 else None)


def _overall(c, sid):
    rows = c.get(ROUTES["ass"].format(sid)).json()["axes"]
    return {a["axis_name"]: a["label"] for a in rows}.get("overall_risk")


@pytest.mark.parametrize("alias", [ALIAS, OWN])
def test_alias_answers_exactly_as_canonical(client, alias):
    for k in ROUTES:
        a, c = _get(client, k, alias), _get(client, k, CANON)
        assert a[0] == 200 and a == c, (k, a, c)


@pytest.mark.parametrize("alias", [ALIAS, OWN])
def test_alias_serves_canonical_critical(client, alias):
    assert _overall(client, alias) == "CRITICAL"
    s = client.get(ROUTES["ss"].format(alias)).json()["status"]
    assert s["overall_scored"] is True and s["server_id"] == CANON
    assert "CRITICAL" in client.get(ROUTES["csv"].format(alias)).text
    for row in client.get(ROUTES["ahist"].format(alias)).json()["rows"]:
        assert row["server_id"] == CANON


def test_non_alias_unchanged(client):
    assert _overall(client, SOLO) == "MEDIUM" and _overall(client, CANON) == "CRITICAL"
    assert client.get(ROUTES["ss"].format(SOLO)).json()["status"]["server_id"] == SOLO


def test_identity_off_fails_open_to_listing(client, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert client.get(ROUTES["ass"].format(ALIAS)).json()["axes"] == []
    assert _overall(client, OWN) == "LOW"
    assert client.get(ROUTES["csv"].format(ALIAS)).status_code == 404
    assert client.get(ROUTES["ss"].format(ALIAS)).json()["status"]["overall_scored"] is False


def test_identity_row_to_missing_canonical_fails_open(client):
    db = client.app.dependency_overrides[get_session]()
    db.add(McpServerRegistry(server_id="orphan", name="orphan", registry_source="glama",
                             url="https://example.com/orphan", risk_tier="MEDIUM"))
    db.add(McpLlmAxisScore(id=900, server_id="orphan", axis_name="overall_risk", model_version=MV,
                           label="MEDIUM", label_index=1, p_top=0.7, escalated=False,
                           scored_at=datetime(2026, 12, 20)))
    db.add(ServerIdentity(server_id="orphan", base_key="kg", identity_key="kg", identity_class="merged",
                          canonical_server_id="ghost_gone", rule="test"))
    db.commit()
    assert _overall(client, "orphan") == "MEDIUM"
    assert client.get(ROUTES["ss"].format("orphan")).json()["status"]["server_id"] == "orphan"


def test_unknown_id_keeps_old_answer(client):
    assert client.get(ROUTES["ss"].format("nope")).status_code == 404
    assert client.get(ROUTES["csv"].format("nope")).status_code == 404
    assert client.get(ROUTES["ass"].format("nope")).json()["axes"] == []


def test_alias_of_held_back_canonical_stays_withheld(client):
    """The held-back pool rule (shown_scores) still applies when reached through an alias."""
    db = client.app.dependency_overrides[get_session]()
    db.add(McpServerRegistry(server_id="pool_canon", name="pool_canon", description="pay-per-call x402 tools",
                             registry_source="npm", url="https://github.com/o/paytool", risk_tier="CRITICAL"))
    db.add(McpServerRegistry(server_id="pool_alias", name="pool_alias", description="mirror",
                             registry_source="glama", url="https://glama.ai/mcp/servers/paytool", risk_tier="LOW"))
    db.add(McpLlmAxisScore(id=901, server_id="pool_canon", axis_name="overall_risk", model_version=MV,
                           label="CRITICAL", label_index=1, p_top=0.7, escalated=False,
                           scored_at=datetime(2026, 12, 20)))
    for sid in ("pool_canon", "pool_alias"):
        db.add(ServerIdentity(server_id=sid, base_key="kp", identity_key="kp", identity_class="merged",
                              canonical_server_id="pool_canon", rule="test"))
    db.commit()
    assert _overall(client, "pool_canon") is None          # the pool rule really withholds it here
    for k in ("ass", "asum", "ahist", "csv"):
        assert _get(client, k, "pool_alias") == _get(client, k, "pool_canon"), k
    assert _overall(client, "pool_alias") is None          # never the canonical's CRITICAL via an alias
    assert "CRITICAL" not in client.get(ROUTES["csv"].format("pool_alias")).text
