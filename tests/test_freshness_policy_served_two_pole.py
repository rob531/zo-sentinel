"""r11-183 two-pole: /freshness/policy said the corpus was "fresh" off ONE newest row
while most servers were served a score far past the SLA (prod 2026-12-25: 37,567 of
463,779 scored servers within 7d, 399,338 past 14d, corpus.status "fresh").

Pole B (main): the policy has no per-server answer, so a reader sees only "fresh".
Pole A (fix): served{} counts servers by the age of THEIR served (newest) score with
the gate's own boundary; existing corpus fields are unchanged; cold is "warming",
never a zero; the route always serves (fail visible)."""
import os
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.models import McpLlmAxisScore
import freshness_gate as fg
import freshness_policy_api as fpa


def _engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return eng


def _seed(TS):
    now = datetime.utcnow()
    s = TS()
    rows, i = [], 0
    def add(sid, age_days, mv="v3.4"):
        nonlocal i
        i += 1
        rows.append(McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk",
                                    model_version=mv, scored_at=now - timedelta(days=age_days)))
    add("hot", 0.01)                    # one server rescored a minute ago
    add("hot", 60, "v3.0")                     # its old history row must not count it stale
    add("edge_fresh", 6.9)              # just inside the 7d SLA
    add("edge_aging", 7.1)              # just past it
    add("edge_aging14", 13.9)           # just inside 2x SLA
    add("edge_stale", 14.1)             # just past it
    add("nullonly", 0, "v3.4")          # scored_at NULL below: no age -> not counted
    for n in range(3):
        add(f"aging{n}", 10)            # 7 < age <= 14
    for n in range(6):
        add(f"old{n}", 45)              # > 14
        add(f"old{n}", 80, "v3.0")
    s.add_all(rows); s.commit()
    # server_default=now() fills a None on insert, so NULL it explicitly afterwards
    s.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == "nullonly").update(
        {McpLlmAxisScore.scored_at: None})
    s.commit()
    assert s.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == "nullonly",
                                           McpLlmAxisScore.scored_at.is_(None)).count() == 1
    s.close()


@pytest.fixture()
def client(monkeypatch):
    os.environ.pop("FRESHNESS_SLA_DAYS", None)
    eng = _engine()
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    _seed(TS)
    app = FastAPI(); app.include_router(fpa.router)

    def _override():
        d = TS()
        try:
            yield d
        finally:
            d.close()
    app.dependency_overrides[get_session] = _override
    snap = getattr(fpa, "_served_snapshot", None)
    if snap is not None:
        monkeypatch.setattr(snap, "_session_factory", TS)
        monkeypatch.setattr(snap, "start", lambda: None)   # no daemon in tests
    return TestClient(app), snap


def test_corpus_fields_unchanged_still_pipeline_liveness(client):
    c, _ = client
    j = c.get("/freshness/policy").json()
    assert j["corpus"]["status"] == "fresh"          # newest row is a minute old
    assert j["corpus"]["breaching_sla"] is False
    assert j["sla_days"] == 7


def test_policy_publishes_per_server_served_freshness(client):
    c, snap = client
    assert snap is not None, "no per-server served snapshot on /freshness/policy"
    assert snap.refresh_if_stale(force=True) is True
    j = c.get("/freshness/policy").json()
    served = j["served"]
    assert served["servers_scored"] == 14           # nullonly has no age: not counted
    assert (served["fresh"], served["aging"], served["stale"]) == (2, 5, 7)
    assert served["fresh"] + served["aging"] + served["stale"] == served["servers_scored"]
    assert served["fresh_fraction"] == round(2 / 14, 4)
    assert served["as_of"].endswith("Z")
    assert served["sla_days"] == 7
    assert "single newest" in j["corpus_basis"]


def test_cold_snapshot_is_warming_not_zero_and_route_serves(client):
    c, snap = client
    assert snap is not None, "no per-server served snapshot on /freshness/policy"
    r = c.get("/freshness/policy")
    assert r.status_code == 200
    served = r.json()["served"]
    assert served["status"] == "warming"
    assert "fresh" not in served and "servers_scored" not in served


def test_served_boundary_matches_keyed_gate_per_server():
    eng = _engine(); TS = sessionmaker(bind=eng); _seed(TS)
    s = TS()
    assert hasattr(fg, "served_freshness"), "no per-server corpus freshness in the gate"
    out = fg.served_freshness(s)
    per = {}
    for sid in (["hot", "edge_fresh", "edge_aging", "edge_aging14", "edge_stale"]
                + [f"aging{n}" for n in range(3)] + [f"old{n}" for n in range(6)]):
        st = fg.freshness_envelope(s, sid)["status"]
        per[st] = per.get(st, 0) + 1
    assert per == {"fresh": out["fresh"], "aging": out["aging"], "stale": out["stale"]}
    assert fg.freshness_envelope(s, "nullonly")["status"] == "never_scored"


def test_empty_corpus_fraction_is_none_not_zero():
    eng = _engine(); s = sessionmaker(bind=eng)()
    assert hasattr(fg, "served_freshness"), "no per-server corpus freshness in the gate"
    out = fg.served_freshness(s)
    assert out["servers_scored"] == 0 and out["fresh_fraction"] is None
    assert out["oldest_served_scored_at"] is None
