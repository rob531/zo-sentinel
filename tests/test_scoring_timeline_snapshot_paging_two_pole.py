"""Two-pole: GET /servers/{id}/scoring-timeline pages whole scoring passes, dated and model-named.

limit/offset went to SQL as a ROW limit, but one scoring pass writes 7 rows (one per axis),
so the default limit=10 returned the newest pass plus 3 axes of the one before, serving
overall_risk None for it ("axis not emitted"). Snapshots also carried no time and no model,
so passes from three different models read as one undated score moving.
Prod 2026-12-25: 418,646 of 463,599 servers have >=2 passes, all of them multi-model;
server 01659b6a... default call -> snapshots of [7, 3] axes, p_top 0.8776 / None.

Pole A (this branch): every snapshot is a whole pass and names scored_at + model_versions.
Pole B (origin/main logic swapped in): partial snapshot and no scored_at/model_versions -> FAIL.
"""
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import scoring_timeline_api as T
from app.db import get_session
from app.models import Base, McpLlmAxisScore

PASSES = [(datetime(2026, 10, 3, 20, 39), "v3.0_40974559", 0.7336),
          (datetime(2026, 10, 15, 9, 0), "v3.4_4971edc314ed", 0.8382),
          (datetime(2026, 10, 26, 10, 32), "v5_lifecycle_20261024", 0.8776)]


def _client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng)
    with S() as db:
        i = 1
        for at, mv, p in PASSES:
            for ax in T.AXES:
                db.add(McpLlmAxisScore(id=i, server_id="srv", axis_name=ax, model_version=mv,
                                       label="HIGH", p_top=p, scored_at=at))
                i += 1
        db.commit()

    def sess():
        db = S()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(T.router)
    app.dependency_overrides[get_session] = sess
    return TestClient(app)


def _axes(snap):
    return sum(1 for ax in T.AXES if snap.get(ax))


def test_default_call_serves_only_whole_passes():
    snaps = _client().get("/servers/srv/scoring-timeline").json()["snapshots"]
    assert [_axes(s) for s in snaps] == [7, 7, 7], snaps


def test_snapshot_names_its_time_and_model():
    snaps = _client().get("/servers/srv/scoring-timeline").json()["snapshots"]
    assert [s.get("model_versions") for s in snaps] == [
        ["v5_lifecycle_20261024"], ["v3.4_4971edc314ed"], ["v3.0_40974559"]], snaps
    assert [(s.get("scored_at") or "")[:10] for s in snaps] == ["2026-10-26", "2026-10-15", "2026-10-03"]


def test_limit_and_offset_count_passes():
    c = _client()
    one = c.get("/servers/srv/scoring-timeline", params={"limit": 1, "offset": 1}).json()["snapshots"]
    assert len(one) == 1 and _axes(one[0]) == 7 and one[0]["overall_risk"]["p_top"] == 0.8382, one
    assert c.get("/servers/srv/scoring-timeline", params={"offset": 3}).json()["snapshots"] == []


def test_values_unchanged_newest_first():
    # invariance: same p_top/label values, same newest-first order as before
    snaps = _client().get("/servers/srv/scoring-timeline", params={"limit": 100}).json()["snapshots"]
    assert [s["overall_risk"]["p_top"] for s in snaps] == [0.8776, 0.8382, 0.7336]
    assert all(s["overall_risk"]["label"] == "HIGH" for s in snaps)


def test_unknown_server_is_empty():
    assert _client().get("/servers/nobody/scoring-timeline").json() == {"snapshots": []}


def test_mixed_model_pass_names_every_model():
    c = _client()
    gen = c.app.dependency_overrides[get_session]()
    db = next(gen)
    at = datetime(2026, 12, 6, 20, 17)
    db.add(McpLlmAxisScore(id=900, server_id="srv", axis_name="overall_risk", model_version="v6b",
                           label="LOW", p_top=0.2, scored_at=at))
    db.add(McpLlmAxisScore(id=901, server_id="srv", axis_name="auth_strength", model_version="v6a",
                           label="LOW", p_top=0.3, scored_at=at))
    db.commit()
    snaps = c.get("/servers/srv/scoring-timeline", params={"limit": 100}).json()["snapshots"]
    mixed = [s for s in snaps if (s["scored_at"] or "").startswith("2026-12-06")]
    assert len(mixed) == 1 and mixed[0]["model_versions"] == ["v6a", "v6b"], snaps
    assert mixed[0]["overall_risk"]["p_top"] == 0.2 and mixed[0]["auth_strength"]["p_top"] == 0.3
