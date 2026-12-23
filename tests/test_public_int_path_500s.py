"""r11-99: two public GET routes answered 500 in prod on an int path param.

1. GET /disputes/{dispute_id} and /disputes/{dispute_id}/axes (dispute_detail_api)
   bound the id as ::INTEGER, so any id above int32 max (2147483648, 2**63)
   raised in Postgres -> unauth 500. Fix: the path param declares le=int32 max,
   so FastAPI answers 422 before any SQL runs.
2. GET /servers/{server_id}/scorecard (root server_scorecard_api) typed server_id
   as int against the varchar mcp_llm_axis_scores.server_id, so EVERY call 500d
   (character varying = bigint). Fix: unregistered from the spine, staged twin
   vetoed (same shape as r11-90 / #17750).

The dispute router is mounted on a fresh app with an in-memory session, so this
test does not depend on CI mounting the spine (CI's pytest boot mounts none of it).
"""
from __future__ import annotations

import json
import pathlib
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Base, get_session  # noqa: E402
from app.models import McpScoreDispute, McpServerRegistry  # noqa: E402
import dispute_detail_api  # noqa: E402

INT32_MAX = 2**31 - 1
INT32_MIN = -(2**31)


def _client() -> TestClient:
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    ts = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = ts()
    s.add(McpServerRegistry(server_id="srv1", name="Example", url="https://example.com"))
    s.add(McpScoreDispute(id=1, server_id="srv1", submitted_by="alice",
                          proposed_overall_risk="MEDIUM",
                          proposed_axes={"overall_risk": "MEDIUM"},
                          reason_category="axis_error", explanation="x",
                          status="pending"))
    s.commit()
    s.close()

    app = FastAPI()
    app.include_router(dispute_detail_api.router)

    def _session():
        d = ts()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _session
    return TestClient(app)


def test_dispute_id_outside_int32_is_422_not_sql():
    c = _client()
    for bad in (INT32_MAX + 1, 2**63, 2**63 - 1, INT32_MIN - 1, -(2**63), -(2**63) - 1):
        for suffix in ("", "/axes"):
            r = c.get(f"/disputes/{bad}{suffix}")
            assert r.status_code == 422, (bad, suffix, r.status_code, r.text)


def test_dispute_valid_ids_unchanged():
    c = _client()
    assert c.get("/disputes/1").status_code == 200
    assert c.get("/disputes/1/axes").status_code == 200
    # The largest storable id still reaches the handler (404, not 422).
    assert c.get(f"/disputes/{INT32_MAX}").status_code == 404
    assert c.get(f"/disputes/{INT32_MAX}/axes").status_code == 404
    assert c.get("/disputes/0").status_code == 404
    assert c.get("/disputes/-1").status_code == 404
    assert c.get(f"/disputes/{INT32_MIN}").status_code == 404
    assert c.get(f"/disputes/{INT32_MIN}/axes").status_code == 404


def test_scorecard_route_unregistered_and_twin_vetoed():
    from app import _spine_generated

    names = {m["name"] for m in _spine_generated.SPINE_MOUNTS}
    assert "server_scorecard_api" not in names
    assert not (ROOT / "services/active/server_scorecard_api/service.toml").exists()
    veto = ROOT / "services/staged/server_scorecard_api/_veto.json"
    assert veto.exists()
    v = json.loads(veto.read_text(encoding="utf-8"))
    assert v.get("by") and v.get("reason")
    # No other live spine module may be pointed at the vetoed root module.
    assert all(m["import_path"] != "server_scorecard_api" for m in _spine_generated.SPINE_MOUNTS)


def test_scoring_delta_takes_a_text_server_id():
    # 2026-12-23: GET /api/scoring/delta typed server_id as int, so Postgres compared the
    # varchar mcp_llm_axis_scores.server_id with an integer and every call answered 500.
    # SQLite coerces the two silently, so the type is asserted on the route itself.
    import inspect
    from services.active.axis_score_delta_consumer import router as delta

    fn = next(r.endpoint for r in delta.router.routes if r.path == "/api/scoring/delta")
    assert inspect.signature(fn).parameters["server_id"].annotation in (str, "str")

    c = _client()
    c.app.include_router(delta.router)
    r = c.get("/api/scoring/delta", params={"server_id": "61f9b957cf64a3d2009a14dbe8ca5280"})
    assert r.status_code == 200 and r.json() == {"server_id": "61f9b957cf64a3d2009a14dbe8ca5280", "axes": []}
    assert c.get("/api/scoring/delta", params={"server_id": "x" * 129}).status_code == 422
    assert c.get("/api/scoring/delta").status_code == 422
