import math

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional
from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.db import SessionLocal, get_session
from app.models import McpLlmAxisScore
from app.read_surface_guard import SNAPSHOT_TTL_SECONDS, SharedSnapshot, timeout_as_503

router = APIRouter()

AXES = [
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface"
]
DEFAULT_BAND_COUNT = 5

class AxisDistributionResponse(BaseModel):
    axes: Dict[str, Dict[str, object]]

class AxisDistribution(BaseModel):
    total_rows: int
    band_edges: List[float]
    band_counts: List[int]

@router.get("/servers/axis-distribution", response_model=AxisDistributionResponse)
def get_axis_distribution(
    axis: Optional[str] = None,
    band_count: int = Query(DEFAULT_BAND_COUNT, ge=1, le=50),
    session: Session = Depends(get_session)
):
    if axis and axis not in AXES:
        raise HTTPException(status_code=400, detail="Invalid axis name")
    wanted = [axis] if axis else AXES

    # The default view (the one the site links to) is served from a snapshot one
    # elected worker recomputes every few hours: each live call is two full scans of
    # mcp_llm_axis_scores (57 s cold, ~4 s warm on prod, 2026-12-24). Each axis is
    # banded on its own, so a one-axis request is a slice of the same snapshot. Any
    # other band_count, or a missing / stale / malformed snapshot, runs live as before.
    if band_count == DEFAULT_BAND_COUNT:
        cached = _snapshot_axes(_snapshot.peek(session, max_age_seconds=_snapshot.ttl_seconds), wanted)
        if cached is not None:
            return {"axes": cached}
    try:
        return {"axes": _distribution(wanted, band_count, session)}
    except OperationalError as exc:
        raise timeout_as_503(exc)


def _snapshot_axes(payload, wanted: List[str]) -> Optional[dict]:
    """The wanted axes from a snapshot payload, or None unless every one is there and
    well formed (None means: compute live)."""
    axes = (payload or {}).get("axes") if isinstance(payload, dict) else None
    if not isinstance(axes, dict):
        return None
    out = {}
    for a in wanted:
        d = axes.get(a)
        if not _well_formed_axis(d):
            return None
        out[a] = d
    return out


def _count(v) -> bool:
    return type(v) is int and v >= 0  # bool is not a count


def _edge(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def _well_formed_axis(d) -> bool:
    if not isinstance(d, dict):
        return False
    total, edges, counts = d.get("total_rows"), d.get("band_edges"), d.get("band_counts")
    return (_count(total)
            and isinstance(edges, list) and len(edges) == DEFAULT_BAND_COUNT + 1
            and all(_edge(e) for e in edges)
            and all(edges[i] <= edges[i + 1] for i in range(DEFAULT_BAND_COUNT))
            and isinstance(counts, list) and len(counts) == DEFAULT_BAND_COUNT
            and all(_count(c) for c in counts)
            and sum(counts) == total)


def _compute_default(db: Session) -> dict:
    return {"axes": _distribution(AXES, DEFAULT_BAND_COUNT, db)}


_snapshot = SharedSnapshot(
    "axis_distribution", _compute_default, SessionLocal,
    advisory_lock_key=667005, ttl_seconds=SNAPSHOT_TTL_SECONDS)


def _distribution(axes: List[str], band_count: int, session: Session) -> dict:
    """Band the scores inside the database. Fetching them meant over a million rows per
    axis in the web worker's memory on every request."""
    name, p = McpLlmAxisScore.axis_name, McpLlmAxisScore.p_top
    in_scope = and_(name.in_(axes), p.is_not(None))
    edges = {}
    for a, lo, hi in session.execute(
            select(name, func.min(p), func.max(p)).where(in_scope).group_by(name)):
        lo, width = float(lo), (float(hi) - float(lo)) / band_count
        edges[a] = [lo + i * width for i in range(band_count + 1)]

    result = {a: {"total_rows": 0,
                  "band_edges": [0.0] * (band_count + 1),
                  "band_counts": [0] * band_count} for a in axes}
    if not edges:
        return result

    def in_band(i):
        return case(*[(name == a, and_(p >= e[i], p < e[i + 1])) for a, e in edges.items()])

    # the last band takes everything the others do not, so the maximum is counted
    bands = [func.sum(case((in_band(i), 1), else_=0)) for i in range(band_count - 1)]
    for a, total, *counts in session.execute(
            select(name, func.count(), *bands).where(in_scope).group_by(name)):
        counts = [int(c) for c in counts]
        result[a] = {"total_rows": int(total), "band_edges": edges[a],
                     "band_counts": counts + [int(total) - sum(counts)]}
    return result

if __name__ == "__main__":
    from sqlalchemy.pool import StaticPool
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models import Base

    # Setup in-memory SQLite for testing
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    app = FastAPI()
    app.include_router(router)

    # Override dependency for testing
    app.dependency_overrides[get_session] = lambda: SessionLocal()

    # Seed test data
    with SessionLocal() as session:
        test_data = [
            {"axis_name": "overall_risk", "p_top": 0.1},
            {"axis_name": "overall_risk", "p_top": 0.2},
            {"axis_name": "overall_risk", "p_top": 0.3},
            {"axis_name": "auth_strength", "p_top": 0.4},
            {"axis_name": "auth_strength", "p_top": 0.5},
            {"axis_name": "capability_breadth", "p_top": 0.6},
            {"axis_name": "data_sensitivity", "p_top": 0.7},
            {"axis_name": "network_egress", "p_top": 0.8},
            {"axis_name": "maintainer_trust", "p_top": 0.9},
            {"axis_name": "exploit_surface", "p_top": 1.0},
        ]
        for i, data in enumerate(test_data, 1):
            session.add(McpLlmAxisScore(id=i, server_id=f"s{i}", model_version="v", **data))
        session.commit()

    client = TestClient(app)
    response = client.get("/servers/axis-distribution")

    assert response.status_code == 200
    data = response.json()
    assert "axes" in data
    assert len(data["axes"]) == 7
    for axis in data["axes"]:
        assert "total_rows" in data["axes"][axis]
        assert "band_edges" in data["axes"][axis]
        assert "band_counts" in data["axes"][axis]
        assert isinstance(data["axes"][axis]["total_rows"], int)
        assert isinstance(data["axes"][axis]["band_edges"], list)
        assert isinstance(data["axes"][axis]["band_counts"], list)
        assert len(data["axes"][axis]["band_edges"]) == 6  # band_count + 1
        assert len(data["axes"][axis]["band_counts"]) == 5  # band_count
        assert sum(data["axes"][axis]["band_counts"]) == data["axes"][axis]["total_rows"]

    print("PASS")