"""Two-pole test: GET /search/servers/{id}/axes returns ONE served row per axis (r11-191).

The route promised "all 7 axis scores ... (current if omitted)" but returned EVERY stored
history row, ordered by axis name only. mcp_llm_axis_scores keeps one row per
(server, axis, model_version), so on prod 2026-12-25 418,646 of 463,986 scored servers had
more than one row per axis (up to 4 model versions) and 305,009 had conflicting labels
across versions: the response held 14-28 rows with contradictory overall_risk labels.

The served pick is the same as /servers/{id}/risk_axes (#18693), /verdict_summary (#18688)
and /export (#18687): the serving allowlist first, then newest scored_at (undated = oldest,
id breaks ties).

Pole A (this branch): one row per axis, the newest one; the allowlist excludes a newer
unlisted version; ?model_version= still returns that version.
Pole B (origin/main): several rows per axis come back -> FAIL.

Fixtures insert the OLDEST version LAST and with the highest id, so a "last row wins" or
"highest id wins" implementation cannot pass by coincidence.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpServerRegistry, Org
from app.security import Principal, get_principal

import org_entity_search_api

_ORG = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
_AXES = ["overall_risk", "auth_strength", "exploit_surface"]
# (model_version, scored_at, label, id) -- newest first in time, but inserted so the
# OLDEST row is last and carries the largest id.
_VERSIONS = [
    ("v3.0", datetime(2026, 11, 24, 15, 39), "MEDIUM", 10),   # newest
    ("v5", datetime(2026, 10, 26, 10, 32), "HIGH", 20),
    ("v3.4", datetime(2026, 10, 15, 14, 26), "CRITICAL", 30),  # oldest, highest id
]


def _mk(rows=_VERSIONS, undated=False):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(Org(id=_ORG, name="o"))
    db.add(McpServerRegistry(server_id="srv-1", name="n", url="https://srv-1"))
    for mv, ts, label, base_id in rows:
        for i, axis in enumerate(_AXES):
            db.add(McpLlmAxisScore(id=base_id + i, server_id="srv-1", axis_name=axis,
                                   model_version=mv, label=label, label_index=1, p_top=0.5,
                                   scored_at=ts))
    if undated:
        for i, axis in enumerate(_AXES):
            db.add(McpLlmAxisScore(id=900 + i, server_id="srv-1", axis_name=axis,
                                   model_version="v0", label="LOW", label_index=0, p_top=0.5,
                                   scored_at=None))
    db.commit()
    if undated:
        # scored_at has server_default=now(): a None on insert gets the default, so null it after.
        db.query(McpLlmAxisScore).filter(McpLlmAxisScore.model_version == "v0").update(
            {McpLlmAxisScore.scored_at: None})
        db.commit()
    app = FastAPI()
    app.include_router(org_entity_search_api.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id="u", org_id=_ORG, role="member")
    return TestClient(app)


@pytest.fixture(autouse=True)
def _no_allowlist(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)


def _by_axis(r):
    assert r.status_code == 200, r.text
    body = r.json()
    axes = [row["axis_name"] for row in body]
    assert len(axes) == len(set(axes)), f"duplicate axes returned: {axes}"
    return {row["axis_name"]: row for row in body}


def test_one_row_per_axis_newest_version():
    got = _by_axis(_mk().get("/search/servers/srv-1/axes"))
    assert sorted(got) == sorted(_AXES)
    assert {a: got[a]["model_version"] for a in got} == {a: "v3.0" for a in _AXES}
    assert got["overall_risk"]["label"] == "MEDIUM"


def test_undated_row_is_oldest():
    got = _by_axis(_mk(undated=True).get("/search/servers/srv-1/axes"))
    assert all(row["model_version"] == "v3.0" for row in got.values())


def test_serving_allowlist_excludes_newer_unlisted(monkeypatch):
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v5,v3.4")
    got = _by_axis(_mk().get("/search/servers/srv-1/axes"))
    assert all(row["model_version"] == "v5" for row in got.values())
    assert got["overall_risk"]["label"] == "HIGH"


def test_explicit_model_version_still_served():
    got = _by_axis(_mk().get("/search/servers/srv-1/axes?model_version=v3.4"))
    assert all(row["model_version"] == "v3.4" for row in got.values())
    assert got["overall_risk"]["label"] == "CRITICAL"


def test_unknown_server_empty():
    r = _mk().get("/search/servers/nope/axes")
    assert r.status_code == 200 and r.json() == []
