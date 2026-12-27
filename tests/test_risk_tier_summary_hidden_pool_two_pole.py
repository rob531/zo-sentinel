"""Two-pole test: public /risk_tier_summary and /report/risk-tiers-by-source leave the hidden
agent-payments pool out (r11-309).

served_tier.registry_target leaves a hidden pool row's registry tier untouched (stale, the
pre-recalibration label) and every per-server surface withholds it (rating_view.tier_hidden).
Both public count reports still counted those rows under the stale tier.

Pole A (this branch): the hidden pool listing "px" (CRITICAL, name says x402) is not counted;
the released pool listing "ph" (its served version is the hybrid) still is; a hidden pool ALIAS
"pa" is subtracted once, not twice; a server whose text only matches the _pool_sql superset
("payments" in a non-pool phrase) is still counted; the two reports agree. A failing pool read
fails open to the stored count (display only), and with the alias matrix unknown every hidden
pool listing is left out.
Pole B (origin/main): CRITICAL 1 for the hidden "px" -> FAIL.
"""
from datetime import datetime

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

# (server_id, source, name, tier)
ROWS = [
    ("gh", "github", "plain-tool", "LOW"),
    ("px", "github", "acme-x402-pay", "CRITICAL"),          # hidden pool, own listing
    ("ph", "github", "beta-x402-gateway", "HIGH"),          # pool, hybrid-released -> counted
    ("pa", "glama", "acme-x402-pay", "HIGH"),               # hidden pool ALIAS of px
    ("sp", "npm", "stripe payments dashboard", "MEDIUM"),   # _pool_sql superset only -> counted
]
CANON = {"gh": "gh", "px": "px", "ph": "ph", "pa": "px", "sp": "sp"}
H, V34 = "v6c_x402_hybrid", "v3.4_4971edc314ed"
# (server_id, model_version, scored_at day or None). ph serves the hybrid (newest); px has an
# OLDER hybrid row, so it holds a hybrid score but serves v3.4 and stays hidden.
SCORES = [("px", V34, 20), ("px", H, 10), ("pa", V34, 20), ("ph", V34, 5), ("ph", H, 20),
          ("gh", V34, None), ("gh", "v3.0_40974559", None), ("sp", V34, 3), ("sp", H, 3)]   # sp: a scored_at tie -> the reference decides


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


def _seed(S):
    with S() as s:
        for sid, src, name, tier in ROWS:
            s.add(Mo.McpServerRegistry(server_id=sid, registry_source=src, name=name,
                                       url="https://" + sid, risk_tier=tier))
        for sid, canon in CANON.items():
            s.add(Mo.ServerIdentity(server_id=sid, base_key="k" + canon, identity_key="k" + canon,
                                    identity_class="merged" if canon == "px" else "single",
                                    canonical_server_id=canon, rule="t"))
        for i, (sid, mv, day) in enumerate(SCORES, 1):
            s.add(Mo.McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk", label="HIGH",
                                     model_version=mv, scored_at=day and datetime(2026, 12, day)))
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


@pytest.fixture()
def S(monkeypatch):
    import app.db as D
    eng = _engine()
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    _seed(S)
    monkeypatch.setattr(D, "SessionLocal", S)
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", RT._compute_alias_matrix)
    if hasattr(RT, "_HIDDEN_POOL"):
        monkeypatch.setattr(RT._HIDDEN_POOL, "get", RT._compute_hidden_pool_matrix)
    return S


def test_hidden_pool_not_counted(S):
    body = _client(S).get("/risk_tier_summary").json()
    assert "CRITICAL" not in body, body        # px's stale, withheld tier
    assert body == {"LOW": 1, "HIGH": 1, "MEDIUM": 1}, body


def test_reports_agree(S):
    c = _client(S)
    summary = c.get("/risk_tier_summary").json()
    collapsed = {}
    for row in c.get("/report/risk-tiers-by-source").json():
        for t, n in row["tier_counts"].items():
            collapsed[t] = collapsed.get(t, 0) + n
    assert summary == collapsed


def test_pool_alias_subtracted_once(S):
    # pa is an alias (subtracted by the alias matrix) AND hidden pool: HIGH must still be 1 (ph)
    assert _client(S).get("/risk_tier_summary").json().get("HIGH") == 1


def test_superset_only_match_still_counted(S):
    assert _client(S).get("/risk_tier_summary").json().get("MEDIUM") == 1


def test_failing_pool_read_fails_open(S, monkeypatch):
    def boom():
        raise RuntimeError("read failed")
    monkeypatch.setattr(RT._HIDDEN_POOL, "get", boom)
    body = _client(S).get("/risk_tier_summary").json()
    assert body.get("CRITICAL") == 1          # stored count, the behaviour before r11-309


def test_alias_matrix_unknown_leaves_all_hidden_out(S, monkeypatch):
    monkeypatch.setattr(RT._ALIAS_MATRIX, "get", lambda: {})
    body = _client(S).get("/risk_tier_summary").json()
    # per-listing (no alias subtraction), hidden px AND pa both left out
    assert body == {"LOW": 1, "HIGH": 1, "MEDIUM": 1}, body


def test_served_versions_equals_latest_model_version(S, monkeypatch):
    """The batched read must pick what each page serves, allowlist off and on."""
    import serving_model_allowlist as SA
    import verdict_breakdown_api as V
    ids = sorted(CANON) + ["missing"]
    for allow in (None, frozenset({V34, "v3.0_40974559"})):
        monkeypatch.setattr(SA, "serving_model_allowlist", lambda allow=allow: allow)
        monkeypatch.setattr(V, "serving_model_allowlist", lambda allow=allow: allow)
        with S() as db:
            got = RT.served_versions(db, ids)
            want = {sid: V._latest_model_version(db, sid) for sid in ids}
        assert got == want, (allow, got, want)
        if allow is None:   # ph serves its newer hybrid; px's hybrid row is older
            assert got["ph"] == H and got["px"] == V34 and got["missing"] is None, got
