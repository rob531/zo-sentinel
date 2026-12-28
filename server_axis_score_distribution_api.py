import math

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional
from sqlalchemy import case, func, literal, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.db import SessionLocal, get_session
from app.models import McpLlmAxisScore
from app.read_surface_guard import SNAPSHOT_TTL_SECONDS, SharedSnapshot, timeout_as_503
from serving_model_allowlist import serving_model_allowlist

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
# What a snapshot was computed over. A snapshot without it was banded over every history row
# (before r11-205) and is never served: the route computes live until the refresher replaces it.
BASIS = "newest_per_server_axis"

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
    if not isinstance(payload, dict) or payload.get("basis") != BASIS:
        return None
    axes = payload.get("axes")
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
    return {"basis": BASIS, "axes": _distribution(AXES, DEFAULT_BAND_COUNT, db)}


_snapshot = SharedSnapshot(
    "axis_distribution", _compute_default, SessionLocal,
    advisory_lock_key=667005, ttl_seconds=SNAPSHOT_TTL_SECONDS,
    is_current=lambda payload: isinstance(payload, dict) and payload.get("basis") == BASIS)


def _newest(axes: List[str]):
    """(axis_name, p_top) of the score each server serves on each axis: the same pick as
    /axis-scores/summary/{id}, /servers/{id}/risk_axes (#18693), /verdict_summary (#18688),
    /export (#18687) and /scoring/axis-summary (#18763). Serving allowlist first, then the
    newest scored_at (NULL oldest, id breaks ties). A server whose newest row has no p_top
    shows none on that axis, so it is left out after the pick, never replaced by an older row.

    r11-205: the route used to band EVERY history row. On prod 2026-12-26 that was 1,207,583
    rows per axis for 465,118 scored servers (three model versions of history), so a server
    counted once per rescore and the retired versions shaped the bands (overall_risk top band
    13.4% of rows vs 15.5% of the scores servers actually serve)."""
    s = McpLlmAxisScore
    rn = func.row_number().over(
        partition_by=(s.server_id, s.axis_name),
        order_by=(s.scored_at.is_(None), s.scored_at.desc(), s.id.desc()))
    q = select(s.axis_name.label("axis_name"), s.p_top.label("p_top"), rn.label("rn")) \
        .where(s.axis_name.in_(axes))
    allowlist = serving_model_allowlist()
    if allowlist is not None:
        q = q.where(s.model_version.in_(allowlist))
    picked = q.subquery("picked")
    return select(picked.c.axis_name, picked.c.p_top) \
        .where(picked.c.rn == 1, picked.c.p_top.is_not(None)).cte("newest")


def _distribution(axes: List[str], band_count: int, session: Session) -> dict:
    """Band each server's served score per axis inside the database, in one pass over the
    newest rows (fetching them meant ~465k rows per axis in the web worker's memory).

    total_rows is the number of newest rows banded = servers that show a p_top on the axis.
    Band i is [edge_i, edge_i+1); the last band takes everything the others do not, so the
    maximum is counted. The band index is the number of inner edges a score reaches, with
    each edge computed as lo + i * ((hi - lo) / band_count), the same float expression the
    returned band_edges use, so a score on an edge lands where the edges say."""
    n = _newest(axes)
    lims = select(n.c.axis_name, func.min(n.c.p_top).label("lo"), func.max(n.c.p_top).label("hi")) \
        .group_by(n.c.axis_name).cte("lims")
    width = (lims.c.hi - lims.c.lo) / float(band_count)
    band = sum((case((n.c.p_top >= lims.c.lo + i * width, 1), else_=0)
                for i in range(1, band_count)), literal(0))

    result = {a: {"total_rows": 0,
                  "band_edges": [0.0] * (band_count + 1),
                  "band_counts": [0] * band_count} for a in axes}
    stmt = select(n.c.axis_name, lims.c.lo, lims.c.hi, band.label("band"), func.count()) \
        .select_from(n.join(lims, n.c.axis_name == lims.c.axis_name)) \
        .group_by(n.c.axis_name, lims.c.lo, lims.c.hi, band)
    for a, lo, hi, b, c in session.execute(stmt):
        d = result[a]
        if d["total_rows"] == 0:
            lo, w = float(lo), (float(hi) - float(lo)) / band_count
            d["band_edges"] = [lo + i * w for i in range(band_count + 1)]
        d["band_counts"][min(int(b), band_count - 1)] += int(c)
        d["total_rows"] += int(c)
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