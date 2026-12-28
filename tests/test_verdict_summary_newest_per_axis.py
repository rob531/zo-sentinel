"""GET /verdict_summary/{server_id} serves the newest row per axis, not the last history row.

Prod 2026-12-25 (unauth, 225 scored servers sampled from /servers): /verdict_summary built its
`axes` dict by looping over EVERY stored score row, so whichever model version came last in table
order won. 69 of the 225 servers served an older version's axes there, and 15 served a different
overall_risk label from the newest row (e.g. 0000576621ddcfb4: HIGH here, MEDIUM on
/axis-scores/summary and in its risk_tier). It must pick the same row per axis as
GET /axis-scores/summary/{id} and /export/{id}: serving allowlist first, then the newest
scored_at (NULL oldest, id breaks ties).
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry

import axis_scores_query_api
import verdict_summary_api

SID = "srv_hist"
AXES = ("overall_risk", "auth_strength", "network_egress")
# (model_version, scored_at, overall label); inserted out of date order on purpose, so the LAST
# row in table order (v3.4) is not the newest (v5) -- the prod shape.
VERSIONS = [("v3.0", datetime(2026, 10, 3), "HIGH"),
            ("v5", datetime(2026, 10, 26), "CRITICAL"),
            ("v3.4", datetime(2026, 10, 15), "MEDIUM")]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(McpServerRegistry(server_id=SID, name="t", registry_source="npm", risk_tier="CRITICAL"))
    n = 0
    for mv, at, overall in VERSIONS:
        for ax in AXES:
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=SID, axis_name=ax, model_version=mv,
                                   label=overall if ax == "overall_risk" else f"{ax}-{mv}",
                                   label_index=n % 4, p_top=round(0.1 + n / 100, 4),
                                   p_critical=0.3, p_danger=0.2, escalated=False, scored_at=at))
    db.commit()
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.include_router(verdict_summary_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _axes(c):
    r = c.get(f"/verdict_summary/{SID}")
    assert r.status_code == 200, r.text
    return r.json()["axes"]


def test_one_entry_per_axis(client):
    assert sorted(_axes(client)) == sorted(AXES)


def test_overall_is_the_newest_verdict_not_the_last_row(client):
    assert _axes(client)["overall_risk"]["label"] == "CRITICAL"


def test_every_axis_comes_from_the_newest_version(client):
    axes = _axes(client)
    for ax in AXES:
        if ax != "overall_risk":
            assert axes[ax]["label"] == f"{ax}-v5", (ax, axes[ax])


def test_agrees_with_the_served_summary_route(client):
    served = client.get(f"/axis-scores/summary/{SID}").json()["rows"]
    want = {a["axis_name"]: (a["label"], a["p_top"]) for a in served}
    got = {k: (v["label"], v["p_top"]) for k, v in _axes(client).items()}
    assert got == want


def test_allowlist_is_honoured_before_the_pick(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.0,v3.4")
    # newest WITHIN the allowlist (v3.4 MEDIUM), not the older v3.0 HIGH and not the excluded v5
    assert _axes(client)["overall_risk"]["label"] == "MEDIUM"


def test_allowlist_excludes_the_last_table_row(client, monkeypatch):
    # The table's last row is v3.4; an allowlist that drops it must not leak it through.
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.0")
    axes = _axes(client)
    assert axes["overall_risk"]["label"] == "HIGH"
    assert axes["auth_strength"]["label"] == "auth_strength-v3.0"


def test_undated_row_never_beats_a_dated_one():
    # scored_at has a server_default, so an undated row cannot be planted through the DB here;
    # test the sort key the route uses (as the sibling export/summary tests do).
    dated = McpLlmAxisScore(id=1, scored_at=datetime(2026, 1, 1))
    undated = McpLlmAxisScore(id=2, scored_at=None)
    assert verdict_summary_api._recency(dated) > verdict_summary_api._recency(undated)


def test_tier_and_unknown_server_unchanged(client):
    r = client.get(f"/verdict_summary/{SID}")
    assert r.json()["risk_tier"] == "CRITICAL"
    assert "unauth_access" in r.json()
    assert client.get("/verdict_summary/nope").status_code == 404
