"""GET /servers/{id}/axis-scores-summary is a summary: one row per axis, the newest.

Prod 2026-12-24 (server 033899bce2b10bc7eac1bae0b79a2999): the route returned all 21 stored
rows, 7 axes x 3 model versions (v3.0, v3.4, v5), unordered, so overall_risk read HIGH, HIGH
and CRITICAL in one body, while GET /axis-scores/summary/{id} served CRITICAL only.
The two summary routes must agree, and both must honour the serving allowlist.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, McpLlmAxisScore

import axis_scores_query_api
import server_axis_scores_summary_router

SID = "srv_hist"
AXES = ("overall_risk", "auth_strength", "network_egress")
# (model_version, scored_at, overall label); inserted out of date order on purpose
VERSIONS = [("v3.4", datetime(2026, 10, 15), "HIGH"),
            ("v5", datetime(2026, 10, 26), "CRITICAL"),
            ("v3.0", datetime(2026, 10, 14), "HIGH")]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(McpServerRegistry(server_id=SID, name="t", registry_source="npm", risk_tier="CRITICAL"))
    db.add(McpServerRegistry(server_id="other", name="o", registry_source="npm", risk_tier="LOW"))
    n = 0
    for mv, at, overall in VERSIONS:
        for ax in AXES:
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=SID, axis_name=ax, model_version=mv,
                                   label=overall if ax == "overall_risk" else f"{ax}-{mv}",
                                   label_index=n % 4, p_top=round(0.1 + n / 100, 4),
                                   escalated=False, scored_at=at))
    db.add(McpLlmAxisScore(id=99, server_id="other", axis_name="overall_risk", model_version="v9",
                           label="LOW", label_index=0, p_top=0.5, scored_at=datetime(2026, 12, 1)))
    db.commit()
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.include_router(server_axis_scores_summary_router.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _summary(c):
    r = c.get(f"/servers/{SID}/axis-scores-summary")
    assert r.status_code == 200, r.text
    return r.json()


def test_one_row_per_axis(client):
    body = _summary(client)
    names = [a["axis_name"] for a in body["axes"]]
    assert sorted(names) == sorted(AXES), names
    assert body["count"] == len(AXES)


def test_newest_model_wins_not_a_retired_one(client):
    axes = {a["axis_name"]: a for a in _summary(client)["axes"]}
    assert axes["overall_risk"]["label"] == "CRITICAL"
    assert {a["model_version"] for a in axes.values()} == {"v5"}


def test_agrees_with_sibling_summary_route(client):
    mine = {a["axis_name"]: a for a in _summary(client)["axes"]}
    sib = client.get(f"/axis-scores/summary/{SID}")
    assert sib.status_code == 200, sib.text
    sib = {r["axis_name"]: r for r in sib.json()["rows"]}
    assert set(mine) == set(sib)
    for ax in sib:
        for k in ("label", "p_top", "scored_at"):
            assert mine[ax][k] == sib[ax][k], (ax, k, mine[ax][k], sib[ax][k])


def test_serving_allowlist_is_honoured(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.4")
    axes = {a["axis_name"]: a for a in _summary(client)["axes"]}
    assert {a["model_version"] for a in axes.values()} == {"v3.4"}
    assert axes["overall_risk"]["label"] == "HIGH"


def test_unknown_server_is_empty_not_another_servers_rows(client):
    r = client.get("/servers/nope/axis-scores-summary")
    assert r.status_code == 200 and r.json()["axes"] == [] and r.json()["count"] == 0


def test_undated_row_never_beats_a_dated_one():
    R = server_axis_scores_summary_router
    dated = McpLlmAxisScore(id=1, scored_at=datetime(2020, 1, 1))
    undated = McpLlmAxisScore(id=2, scored_at=None)
    assert R._recency(dated) > R._recency(undated)
