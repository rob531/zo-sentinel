"""GET /servers/{server_id}/risk_axes serves the newest row per axis, not the last history row.

Prod 2026-12-25 (unauth; 75 scored servers sampled from /servers): /servers/{id}/risk_axes built
its `axes` dict by looping over EVERY stored score row, so whichever model version came last in
table order won. 23 of the 75 served other axes than /axis-scores/summary/{id}, and 5 served a
different overall_risk label (e.g. 0000576621ddcfb4: HIGH here, MEDIUM on the summary route;
000708e865f06f89161e5df3757f58a2: CRITICAL here, HIGH there). It must pick the same row per axis
as /axis-scores/summary/{id}, /verdict_summary/{id} (#18688) and /export/{id} (#18687): serving
allowlist first, then the newest scored_at (NULL oldest, id breaks ties). The optional
?version= (decision_rule_version) filter still applies before the pick. Found by Argon while
refereeing #18688 (QA-20261225T034732Z-2124).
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
import server_risk_axes_api

SID = "srv_hist"
AXES = ("overall_risk", "auth_strength", "network_egress")
# (model_version, decision_rule_version, scored_at, overall label); inserted out of date order on
# purpose, so the LAST row in table order (v3.0) is the OLDEST, not the newest (v5) -- the prod
# shape -- and within decision rule r1 the last row (v3.0) is older than v3.4.
VERSIONS = [("v3.4", "r1", datetime(2026, 10, 15), "MEDIUM"),
            ("v5", "r2", datetime(2026, 10, 26), "CRITICAL"),
            ("v3.0", "r1", datetime(2026, 10, 3), "HIGH")]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(McpServerRegistry(server_id=SID, name="t", registry_source="npm", risk_tier="CRITICAL"))
    n = 0
    for mv, rule, at, overall in VERSIONS:
        for ax in AXES:
            n += 1
            db.add(McpLlmAxisScore(id=n, server_id=SID, axis_name=ax, model_version=mv,
                                   decision_rule_version=rule,
                                   label=overall if ax == "overall_risk" else f"{ax}-{mv}",
                                   label_index=n % 4, p_top=round(0.1 + n / 100, 4),
                                   p_critical=0.3, p_danger=0.2, escalated=False, scored_at=at))
    db.commit()
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.include_router(server_risk_axes_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _axes(c, qs=""):
    r = c.get(f"/servers/{SID}/risk_axes{qs}")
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
    assert _axes(client)["overall_risk"]["label"] == "MEDIUM"


def test_allowlist_excludes_the_last_table_row(client, monkeypatch):
    # The table's last row is v3.0; an allowlist that drops it must not leak it through.
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v3.4")
    axes = _axes(client)
    assert axes["overall_risk"]["label"] == "MEDIUM"
    assert axes["auth_strength"]["label"] == "auth_strength-v3.4"


def test_version_filter_then_newest_within_it(client):
    # ?version=r1 keeps v3.4 + v3.0 rows (v5 is r2); newest within is v3.4, not the last-row v3.0.
    # overall_risk stays the published tier (the page's, v5); the filtered row's own label is beside it.
    axes = _axes(client, "?version=r1")
    assert client.get(f"/servers/{SID}/risk_axes?version=r1").json()["model_overall_risk"] == "MEDIUM"
    assert axes["overall_risk"]["label"] == "CRITICAL"
    assert axes["network_egress"]["label"] == "network_egress-v3.4"


def test_version_filter_selects_the_other_rule(client):
    # Guard (passes on both poles): the last row in table order (v3.0, r1) must not leak into r2.
    assert _axes(client, "?version=r2")["overall_risk"]["label"] == "CRITICAL"


def test_undated_row_never_beats_a_dated_one():
    dated = McpLlmAxisScore(id=1, scored_at=datetime(2026, 1, 1))
    undated = McpLlmAxisScore(id=2, scored_at=None)
    assert server_risk_axes_api._recency(dated) > server_risk_axes_api._recency(undated)


def test_shape_and_unknown_server_unchanged(client):
    r = client.get(f"/servers/{SID}/risk_axes")
    body = r.json()
    assert set(body) == {"axes", "unauth_access", "model_overall_risk", "server_id",
                         "requested_server_id"}
    assert set(body["axes"]["overall_risk"]) == {"label", "p_top", "p_critical", "p_danger", "escalated"}
    assert body["axes"]["overall_risk"]["escalated"] is False
    assert client.get("/servers/nope/risk_axes").status_code == 404
