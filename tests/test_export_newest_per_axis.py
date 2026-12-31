"""GET /export/{server_id} (and the authed /api/export/server/{id}.csv) export the served rows.

Prod 2026-12-25 (server 033899bce2b10bc7eac1bae0b79a2999, unauth): the CSV carried 21 data rows,
7 axes x 3 model versions, in table order, with no scored_at or model_version column. Its first
overall_risk row read HIGH (a retired v3.0 score) while every served route says CRITICAL, so a
first-match reader of the "audit export" got a verdict the site no longer serves. The export's own
docstring promises "per-server 7-axis rows". It must pick the same row per axis as
GET /axis-scores/summary/{id} (newest scored_at, NULL oldest, id breaks ties) after the serving
allowlist, and both CSV routes must agree.
"""
import csv
import io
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
import verdict_export_router
from clerk_m2m_auth import Principal, get_principal

SID = "srv_hist"
AXES = ("overall_risk", "auth_strength", "network_egress")
# (model_version, scored_at, overall label); inserted out of date order on purpose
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
    app.include_router(verdict_export_router.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(user_id="t", role="admin")
    return TestClient(app)


def _rows(c, path):
    r = c.get(path)
    assert r.status_code == 200, r.text
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["axis_name", "label", "p_top", "p_critical", "p_danger", "model_overall_risk"], rows[0]
    return rows[1:]


def test_one_row_per_axis(client):
    rows = _rows(client, f"/export/{SID}")
    assert sorted(r[0] for r in rows) == sorted(AXES), rows


def test_overall_is_the_served_verdict_not_a_retired_one(client):
    rows = _rows(client, f"/export/{SID}")
    overall = [r for r in rows if r[0] == "overall_risk"]
    assert overall and overall[0][1] == "CRITICAL", overall
    assert all(r[1] == "CRITICAL" for r in overall), overall


def test_agrees_with_the_served_summary_route(client):
    served = client.get(f"/axis-scores/summary/{SID}").json()["rows"]
    want = {a["axis_name"]: (a["label"], str(a["p_top"])) for a in served}
    got = {r[0]: (r[1], r[2]) for r in _rows(client, f"/export/{SID}")}
    assert got == want


def test_authed_csv_route_matches_the_public_one(client):
    assert _rows(client, f"/api/export/server/{SID}.csv") == _rows(client, f"/export/{SID}")


def test_allowlist_is_honoured_before_the_pick(client, monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.0,v3.4")
    overall = [r for r in _rows(client, f"/export/{SID}") if r[0] == "overall_risk"]
    # newest WITHIN the allowlist (v3.4 MEDIUM), not the older v3.0 HIGH and not the excluded v5
    assert [r[1] for r in overall] == ["MEDIUM"], overall


def test_undated_row_never_beats_a_dated_one():
    # scored_at has a server_default, so an undated row cannot be planted through the DB here;
    # test the sort key the route uses (as the sibling summary test does).
    dated = McpLlmAxisScore(id=1, scored_at=datetime(2026, 1, 1))
    undated = McpLlmAxisScore(id=2, scored_at=None)
    assert verdict_export_router._recency(dated) > verdict_export_router._recency(undated)


def test_unknown_server_still_404(client):
    assert client.get("/export/nope").status_code == 404


def test_include_headers_false_still_works(client):
    r = client.get(f"/export/{SID}?include_headers=false")
    assert r.status_code == 200
    first = next(csv.reader(io.StringIO(r.text)))
    assert first[0] in AXES
