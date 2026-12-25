"""GET /servers/ranked-by-risk must not serve a tier the public page hides (held-back pool).

Prod 2026-12-25 (r11-170, unauth): served_tier.registry_target leaves mcp_server_registry.risk_tier
UNTOUCHED for the agent-payments pool (not hybrid-released), so it holds a stale pre-recalibration
tier (1,230 hidden scored servers, 540 HIGH/CRITICAL). /s/{id}, /mcp, /servers/search and (#18847)
/verdict_summary hide it; this list served it raw: a 1,000-row walk of the unfiltered list returned
324d4b6d6e58255e3a088a9094c93ad1 (conduit-mcp) and 9a269be080c99968ca78c9981e65e368 as CRITICAL.

Pole A (fix): a hidden row serves risk_tier/verdict null + tier_withheld true, and a ?risk_tier=
page does not list it; a released row serves its published tier; ordinary rows unchanged.
Pole B (origin/main server_composite_risk_ranking_api.py): the hidden row serves "CRITICAL" -> RED.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import server_composite_risk_ranking_api as RR
from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

HIDDEN = "srv_x402_hidden"      # pool member, newest version not hybrid -> page hides it
RELEASED = "srv_x402_released"  # pool member, newest version hybrid -> page shows it
PLAIN = "srv_plain"             # not in the pool
DESC = {HIDDEN: "pay-per-call x402 tools", RELEASED: "x402 paywall tools", PLAIN: "file tools"}
MV = {HIDDEN: "v3.4_4971edc314ed", RELEASED: "v6c_x402_hybrid", PLAIN: "v3.4_4971edc314ed"}
TIER = {HIDDEN: "CRITICAL", RELEASED: "CRITICAL", PLAIN: "CRITICAL"}   # stored (registry) tier
LABEL = {HIDDEN: "CRITICAL", RELEASED: "MEDIUM", PLAIN: "CRITICAL"}    # newest overall_risk label
TRUST = {HIDDEN: 0.0, RELEASED: 0.1, PLAIN: 0.2}


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid in (HIDDEN, RELEASED, PLAIN):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=DESC[sid], registry_source="npm",
                                 url=f"https://github.com/o/{sid}", risk_tier=TIER[sid], trust_score=TRUST[sid]))
        n += 1
        db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name="overall_risk", model_version=MV[sid],
                               label=LABEL[sid], label_index=1, p_top=0.7, p_critical=0.1, p_danger=0.2,
                               escalated=False, scored_at=datetime(2026, 12, 20)))
    db.commit()
    return db


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(RR.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _rows(c, q=""):
    r = c.get("/servers/ranked-by-risk?limit=100" + q)
    assert r.status_code == 200, r.text
    return {x["server_id"]: x for x in r.json()["servers"]}


def test_hidden_row_serves_no_tier(client):
    h = _rows(client)[HIDDEN]
    assert h["risk_tier"] is None and h["verdict"] is None


def test_hidden_row_is_flagged_withheld(client):
    assert _rows(client)[HIDDEN]["tier_withheld"] is True


def test_hidden_tier_absent_from_body(client):
    r = client.get("/servers/ranked-by-risk?limit=100")
    hidden = [x for x in r.json()["servers"] if x["server_id"] == HIDDEN][0]
    assert "CRITICAL" not in str(hidden)


def test_tier_filter_does_not_list_hidden_row(client):
    assert HIDDEN not in _rows(client, "&risk_tier=CRITICAL")


def test_released_row_serves_published_tier(client):
    d = _rows(client)[RELEASED]
    assert d["risk_tier"] == "MEDIUM" and d["verdict"] == "MEDIUM" and d["tier_withheld"] is False


def test_released_row_not_listed_under_stale_stored_tier(client):
    assert RELEASED not in _rows(client, "&risk_tier=CRITICAL")


def test_plain_row_unchanged(client):
    d = _rows(client)[PLAIN]
    assert d["risk_tier"] == "CRITICAL" and d["verdict"] == "CRITICAL" and not d.get("tier_withheld")
    assert PLAIN in _rows(client, "&risk_tier=CRITICAL")


def test_order_by_trust(client):
    r = client.get("/servers/ranked-by-risk?limit=100")
    assert [x["server_id"] for x in r.json()["servers"]] == [HIDDEN, RELEASED, PLAIN]


def _add(db, sid, desc, tier, trust):
    db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="npm",
                             url=f"https://github.com/o/{sid}", risk_tier=tier, trust_score=trust))
    db.commit()


def test_filtered_total_and_offsets_leave_no_hole(client, db):
    # red-team r11-170: dropping hidden rows AFTER LIMIT left an empty offset with total > offset
    c = client
    j = c.get("/servers/ranked-by-risk?risk_tier=CRITICAL&limit=1&offset=0").json()
    assert j["total"] == 1 and [x["server_id"] for x in j["servers"]] == [PLAIN]
    for k in range(j["total"]):
        assert len(c.get(f"/servers/ranked-by-risk?risk_tier=CRITICAL&limit=1&offset={k}").json()["servers"]) == 1


def test_tie_order_does_not_reveal_stored_tier(db, client):
    # equal trust: a withheld row must not sort by its stored tier among the others
    _add(db, "a_plain_low", "file tools", "LOW", 0.5)
    _add(db, "m_x402_hid", "x402 tools", "CRITICAL", 0.5)
    _add(db, "z_plain_high", "file tools", "HIGH", 0.5)
    ids = [x["server_id"] for x in client.get("/servers/ranked-by-risk?limit=100").json()["servers"]]
    blk = [i for i in ids if i in ("a_plain_low", "m_x402_hid", "z_plain_high")]
    assert blk == ["a_plain_low", "m_x402_hid", "z_plain_high"]   # server_id, not tier


def test_allowlist_without_hybrid_hides_released_row_too(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.4_4971edc314ed")
    d = _rows(client)[RELEASED]
    assert d["risk_tier"] is None and d["tier_withheld"] is True
    assert _rows(client)[PLAIN]["risk_tier"] == "CRITICAL"


def test_lookup_failure_fails_closed(client, monkeypatch):
    import server_registry_search_api as SR

    def boom(*a, **k):
        raise RuntimeError("db hiccup")
    monkeypatch.setattr(SR, "_payments_pool_tiers", boom)
    rows = _rows(client)
    assert rows[HIDDEN]["risk_tier"] is None and rows[RELEASED]["risk_tier"] is None
    assert rows[PLAIN]["risk_tier"] == "CRITICAL"
