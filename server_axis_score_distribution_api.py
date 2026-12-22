from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional
from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.db import get_session
from app.models import McpLlmAxisScore
from app.read_surface_guard import timeout_as_503

router = APIRouter()

class AxisDistributionResponse(BaseModel):
    axes: Dict[str, Dict[str, object]]

class AxisDistribution(BaseModel):
    total_rows: int
    band_edges: List[float]
    band_counts: List[int]

@router.get("/servers/axis-distribution", response_model=AxisDistributionResponse)
def get_axis_distribution(
    axis: Optional[str] = None,
    band_count: int = Query(5, ge=1, le=50),
    session: Session = Depends(get_session)
):
    axes = [
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface"
    ]

    if axis and axis not in axes:
        raise HTTPException(status_code=400, detail="Invalid axis name")

    try:
        return {"axes": _distribution([axis] if axis else axes, band_count, session)}
    except OperationalError as exc:
        raise timeout_as_503(exc)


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