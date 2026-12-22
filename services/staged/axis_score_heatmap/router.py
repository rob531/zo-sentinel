"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the service spine. Injects the real Session via
Depends(get_session) and returns the axis-score heatmap from the app ORM.
Intra-service imports are relative so promotion moves the directory without
rewriting imports.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import BUCKET_RANGES, RISK_AXES, BucketData, HeatmapResponse, get_bucket_index

router = APIRouter(prefix="/api/axis", tags=["axis"])


@router.get("/heatmap", response_model=HeatmapResponse)
def get_heatmap(
    limit: int = Query(default=100, ge=1, le=5000),
    db: Session = Depends(get_session),
) -> HeatmapResponse:
    scores = (
        db.query(McpLlmAxisScore)
        .filter(McpLlmAxisScore.axis_name.in_(RISK_AXES))
        .order_by(McpLlmAxisScore.scored_at.desc())
        .limit(limit)
        .all()
    )
    axis_indexes = {axis: index for index, axis in enumerate(RISK_AXES)}
    bucket_counts = [[0] * len(RISK_AXES) for _ in BUCKET_RANGES]
    unique_servers = set()

    for score in scores:
        unique_servers.add(score.server_id)
        axis_index = axis_indexes.get(score.axis_name)
        if axis_index is None:
            continue
        value = float(score.p_top or 0.0)
        if 0.0 <= value <= 1.0:
            value *= 100.0
        value = min(max(value, 0.0), 99.999999)
        bucket_counts[get_bucket_index(value)][axis_index] += 1

    buckets = [
        BucketData(range=f"{low}-{high}", counts=bucket_counts[index])
        for index, (low, high) in enumerate(BUCKET_RANGES)
    ]
    return HeatmapResponse(
        axes=RISK_AXES,
        buckets=buckets,
        total_servers=len(unique_servers),
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine, checkfirst=True)
    testing_sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def get_test_session():
        session = testing_sessions()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = get_test_session

    try:
        with TestClient(test_app) as client:
            response = client.get("/api/axis/heatmap?limit=100")
            assert response.status_code == 200, f"Expected 200, got {response.status_code}"
            payload = response.json()
            assert len(payload["axes"]) == 7, f"Expected 7 axes, got {len(payload['axes'])}"
            assert len(payload["buckets"]) == 5, f"Expected 5 buckets, got {len(payload['buckets'])}"
            assert payload["total_servers"] == 0, "Expected an empty test table"
        print("PASS")
    finally:
        test_app.dependency_overrides.clear()
        engine.dispose()