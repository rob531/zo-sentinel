"""GET /servers/ranked-by-risk must rank the most severe tier first (r11-174).

Prod 2026-12-25 (read-only): the list ranked by mcp_server_registry.trust_score alone, a legacy
column that says nothing about risk. 607,526 of 692,446 rows are NULL, 80,539 of the rest are 0.0,
values run 0..89, and CRITICAL rows average 5.0 where unassessed rows average 48.9. With server_id
as the next key (#18848, merged, not yet served) the top 100 of the public list was
52 MEDIUM / 38 HIGH / 7 CRITICAL / 3 LOW (first CRITICAL at rank 9, first LOW at rank 19), and
18,005 of the 23,031 CRITICAL rows (NULL trust) ranked below every row with a trust value.

Pole A (fix): CRITICAL > HIGH > MEDIUM > LOW > unassessed, trust_score only inside a tier, server_id
last; the held-back agent-payments pool is left out of the unfiltered list (as the tier-filtered list
and the sitemap already do), so no rank or offset hole depends on its stale stored tier. Offset paging
stays a total order.
Pole B (origin/main server_composite_risk_ranking_api.py): MEDIUM 0.0 ranks above CRITICAL NULL -> RED.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_composite_risk_ranking_api as RR
from app.db import get_session
from app.models import Base, McpServerRegistry

# (server_id, risk_tier, trust_score, description)
ROWS = [
    ("a_medium_zero", "MEDIUM", 0.0, "file tools"),
    ("b_low_zero", "LOW", 0.0, "file tools"),
    ("c_unassessed_zero", "unassessed", 0.0, "file tools"),
    ("d_critical_null", "CRITICAL", None, "file tools"),
    ("e_high_null", "HIGH", None, "file tools"),
    ("f_critical_low_trust", "critical", 3.0, "file tools"),   # lower-case label
    ("g_null_tier", None, 0.0, "file tools"),
    ("h_high_trust", "HIGH", 1.0, "file tools"),
]


def _client(rows, monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    for sid, tier, ts, desc in rows:
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="npm",
                                 url=f"https://github.com/o/{sid}", risk_tier=tier, trust_score=ts))
    db.commit()
    app = FastAPI()
    app.include_router(RR.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _ids(c, q=""):
    r = c.get("/servers/ranked-by-risk?limit=100" + q)
    assert r.status_code == 200, r.text
    return [x["server_id"] for x in r.json()["servers"]]


@pytest.fixture
def client(monkeypatch):
    return _client(ROWS, monkeypatch)


def test_critical_with_null_trust_outranks_medium_zero(client):
    ids = _ids(client)
    assert ids.index("d_critical_null") < ids.index("a_medium_zero")


def test_full_severity_order(client):
    assert _ids(client) == ["f_critical_low_trust", "d_critical_null",   # CRITICAL: trust 3.0, then NULL
                            "h_high_trust", "e_high_null",               # HIGH
                            "a_medium_zero",                             # MEDIUM
                            "b_low_zero",                                # LOW
                            "c_unassessed_zero", "g_null_tier"]          # unassessed / NULL last


def test_low_never_above_high(client):
    ids = _ids(client)
    assert max(ids.index("h_high_trust"), ids.index("e_high_null")) < ids.index("b_low_zero")


def test_top_row_is_critical(client):
    r = client.get("/servers/ranked-by-risk?limit=1").json()
    assert r["servers"][0]["risk_tier"].upper() == "CRITICAL"


def test_limit1_walk_is_total_order(client):
    walk = [client.get(f"/servers/ranked-by-risk?limit=1&offset={k}").json()["servers"][0]["server_id"]
            for k in range(len(ROWS))]
    assert walk == _ids(client) and len(set(walk)) == len(ROWS)


@pytest.mark.parametrize("stored", ["CRITICAL", "HIGH", "MEDIUM", "LOW", "unassessed", None])
def test_pool_row_never_listed_whatever_its_stored_tier(monkeypatch, stored):
    # ranked by tier, a pool row's rank would give its stale stored tier away: it is left out,
    # and the ordinary rows' page is exactly what it is without it
    rows = ROWS + [("e0_x402_pool", stored, 0.0, "pay-per-call x402 tools")]
    c = _client(rows, monkeypatch)
    assert _ids(c) == _ids(_client(ROWS, monkeypatch))


def test_pool_rows_leave_no_offset_hole(monkeypatch):
    # many pool rows ahead of ordinary rows in plain tier order: every offset < total-ish
    # still serves a row, and the limit=1 walk equals the full list (prefix widening works)
    pool = [(f"p{i:03d}_x402", "CRITICAL", None, "x402 tools") for i in range(300)]
    c = _client(ROWS + pool, monkeypatch)
    full = _ids(c)
    assert full == _ids(_client(ROWS, monkeypatch))
    walk = [c.get(f"/servers/ranked-by-risk?limit=1&offset={k}").json()["servers"][0]["server_id"]
            for k in range(len(ROWS))]
    assert walk == full
    assert c.get(f"/servers/ranked-by-risk?limit=1&offset={len(ROWS)}").json()["servers"] == []


def test_offset_past_end_short_circuits(monkeypatch):
    c = _client(ROWS, monkeypatch)
    calls = []
    import server_registry_search_api as SR
    real = SR._pool_sql
    monkeypatch.setattr(SR, "_pool_sql", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert c.get("/servers/ranked-by-risk?limit=10&offset=2147483647").json()["servers"] == []
    assert calls == []   # the pool scan never ran


def test_unfiltered_total_subtracts_pool_count(monkeypatch):
    c = _client(ROWS + [("p_x402", "CRITICAL", None, "x402 tools")], monkeypatch)
    monkeypatch.setattr(RR, "_pool_count", lambda: 1)
    monkeypatch.setattr(RR, "_alias_count", lambda t: 0)
    j = c.get("/servers/ranked-by-risk?limit=100").json()
    assert j["total"] == len(ROWS) == len(j["servers"])


def test_filtered_list_unchanged(client):
    assert _ids(client, "&risk_tier=HIGH") == ["h_high_trust", "e_high_null"]
