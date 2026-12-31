"""POST /api/policy/check judges a list of servers by the caller's own trust policy.

Track trust_policy_check_route. Pole B (origin/main): no customer-policy route exists, the call
404s. Pole A (this change): three worked policies, each with the exact answer for five servers
(LOW, MEDIUM, CRITICAL, unassessed, unknown id) -- the served tier, the rule that decided each
server, nothing stored. Alias -> canonical and held-back pool -> withheld follow /api/compare.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, ServerIdentity

MV = "v3.4_test"
PLAIN = "Pay per tool call, non-custodial settlement."
PAY = "MCP server for monospay - AI agent payments."
LOW, MED, CRIT, NEW, POOL, ALIAS = "s_low", "s_med", "s_crit", "s_new", "s_pool", "s_alias"
FIVE = [LOW, MED, CRIT, NEW, "nope"]


def _app(db):
    from services.active.trust_policy_check_api import router as R
    app = FastAPI()
    app.include_router(R.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


@pytest.fixture
def env(monkeypatch):
    for k in ("SERVING_FULL_MODEL_ALLOWLIST", "IDENTITY_RESOLVE", "UNRATED_DISPLAY"):
        monkeypatch.delenv(k, raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    n = 0
    for sid, desc, label in ((LOW, PLAIN, "LOW"), (MED, PLAIN, "MEDIUM"), (CRIT, PLAIN, "CRITICAL"),
                             (POOL, PAY, "HIGH"), (ALIAS, PLAIN, "LOW")):
        db.add(McpServerRegistry(server_id=sid, name=sid, description=desc, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=label, scan_count=1))
        for axis in ("overall_risk", "maintainer_trust"):
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=axis, label=label, label_index=3,
                                   p_top=0.9, model_version=MV))
    db.add(McpServerRegistry(server_id=NEW, name=NEW, description=PLAIN, registry_source="x",
                             url="https://example.com/" + NEW, scan_count=0))   # listed, never scored
    db.add(ServerIdentity(server_id=ALIAS, base_key="k" + MED, identity_key="k" + MED,
                          identity_class="merged", canonical_server_id=MED, rule="test"))
    db.commit()
    return db, _app(db)


def _run(client, policy, ids):
    r = client.post("/api/policy/check", json={"policy": policy, "server_ids": ids})
    assert r.status_code == 200, r.text
    return r.json()


def _by(j):
    return {(r["requested_server_id"] or r["server_id"]): r for r in j["results"]}


# worked example 1: "nothing above MEDIUM and no unrated/unassessed server" (the strict default)
def test_example_nothing_above_medium_strict(env):
    _, c = env
    j = _run(c, {"max_tier": "MEDIUM"}, FIVE)
    got = {k: (v["verdict"], v["rule"]) for k, v in _by(j).items()}
    assert got == {LOW: ("pass", "ok"), MED: ("pass", "ok"), CRIT: ("fail", "max_tier"),
                   NEW: ("fail", "unassessed"), "nope": ("fail", "not_found")}
    assert j["overall"] == "fail" and j["summary"] == {"total": 5, "pass": 2, "fail": 3}
    assert _by(j)[CRIT]["tier"] == "CRITICAL" and j["stored"] is False


# worked example 2: tolerate unassessed + unknown, still cap at LOW
def test_example_low_only_tolerating_unassessed(env):
    _, c = env
    j = _run(c, {"max_tier": "LOW", "unassessed": "allow", "not_found": "allow"}, FIVE)
    got = {k: (v["verdict"], v["rule"]) for k, v in _by(j).items()}
    assert got == {LOW: ("pass", "ok"), MED: ("fail", "max_tier"), CRIT: ("fail", "max_tier"),
                   NEW: ("pass", "unassessed"), "nope": ("pass", "not_found")}


# worked example 3: no tier cap -> only the unknowns decide
def test_example_no_cap_rejects_only_unknowns(env):
    _, c = env
    j = _run(c, {}, FIVE)
    got = {k: v["verdict"] for k, v in _by(j).items()}
    assert got == {LOW: "pass", MED: "pass", CRIT: "pass", NEW: "fail", "nope": "fail"}
    j2 = _run(c, {"unassessed": "allow", "not_found": "allow"}, FIVE)
    assert j2["overall"] == "pass"


def test_alias_judged_by_its_canonical_tier(env):
    _, c = env
    a = _by(_run(c, {"max_tier": "LOW"}, [ALIAS]))[ALIAS]
    assert a["server_id"] == MED and a["requested_server_id"] == ALIAS
    assert a["tier"] == "MEDIUM" and a["verdict"] == "fail" and a["rule"] == "max_tier"


def test_hidden_pool_listing_is_withheld_never_a_label(env):
    _, c = env
    p = _by(_run(c, {"max_tier": "CRITICAL"}, [POOL]))[POOL]
    assert p["status"] == "withheld" and p["tier"] is None
    assert p["verdict"] == "fail" and p["rule"] == "withheld"
    p2 = _by(_run(c, {"withheld": "allow"}, [POOL]))[POOL]
    assert p2["verdict"] == "pass" and p2["tier"] is None


def test_tier_matches_api_compare(env):
    db, c = env
    import server_compare_api as C
    import verdict_breakdown_api as V
    app = FastAPI(); app.include_router(C.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="t", role="admin")
    cmp_ = {s["server_id"]: s["published_overall_risk"]
            for s in TestClient(app).get(f"/api/compare?ids={LOW},{CRIT}").json()["servers"]}
    got = {r["server_id"]: r["tier"] for r in _run(c, {}, [LOW, CRIT])["results"]}
    assert got == cmp_


def test_stateless_nothing_written(env):
    db, c = env
    tables = [t for t in Base.metadata.sorted_tables]
    before = {t.name: db.execute(select(func.count()).select_from(t)).scalar() for t in tables}
    _run(c, {"max_tier": "LOW"}, FIVE)
    after = {t.name: db.execute(select(func.count()).select_from(t)).scalar() for t in tables}
    assert before == after


def test_bad_requests(env):
    _, c = env
    assert c.post("/api/policy/check", json={"policy": {}, "server_ids": []}).status_code == 400
    assert c.post("/api/policy/check", json={"policy": {}, "server_ids": ["x"] * 51}).status_code == 400
    assert c.post("/api/policy/check", json={"policy": {"max_tier": "SEVERE"}, "server_ids": ["x"]}).status_code == 422
    assert c.post("/api/policy/check", json={"policy": {"unrated": "maybe"}, "server_ids": ["x"]}).status_code == 422
