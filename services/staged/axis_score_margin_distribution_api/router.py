"""router.py -- the service's HTTP surface for axis score margin distributions.

Exposes `router` for the generate_spine/include_spine mount and delegates data
access to the service's relative logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import margin_distribution

router = APIRouter(
    prefix="/api/axis-scores",
    tags=["axis-scores"],
)


class MarginBand(BaseModel):
    band: str
    count: int


class MarginSample(BaseModel):
    server_id: str
    label: str | None = None
    p_top: float | None = None
    p_critical: float | None = None
    p_danger: float | None = None
    margin: float | None = None


class MarginDistributionResponse(BaseModel):
    axis_name: str | None = None
    generated_at: str
    total_rows: int
    bands: list[MarginBand]
    mean_margin: float | None = None
    median_margin: float | None = None
    sample: list[MarginSample]


@router.get("/margin-distribution", response_model=MarginDistributionResponse)
def get_margin_distribution(
    axis_name: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_session),
) -> MarginDistributionResponse:
    return margin_distribution(db, axis_name=axis_name, limit=limit)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpLlmAxisScore

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    db = testing_session()
    try:
        db.add_all(
            [
                McpLlmAxisScore(
                    id="margin-test-wide",
                    server_id="server-wide",
                    axis_name="test-axis",
                    label="wide",
                    model_version="test",
                    probs={"positive": 0.8, "negative": 0.1},
                    p_top=0.8,
                    p_critical=0.8,
                    p_danger=0.1,
                ),
                McpLlmAxisScore(
                    id="margin-test-narrow",
                    server_id="server-narrow",
                    axis_name="test-axis",
                    label="narrow",
                    model_version="test",
                    probs={"positive": 0.55, "negative": 0.45},
                    p_top=0.55,
                    p_critical=0.55,
                    p_danger=0.45,
                ),
                McpLlmAxisScore(
                    id="margin-test-three",
                    server_id="server-three",
                    axis_name="test-axis",
                    label="three",
                    model_version="test",
                    probs={"positive": 0.6, "negative": 0.3, "neutral": 0.1},
                    p_top=0.6,
                    p_critical=0.6,
                    p_danger=0.3,
                ),
                McpLlmAxisScore(
                    id="margin-test-single",
                    server_id="server-single",
                    axis_name="test-axis",
                    label="single",
                    model_version="test",
                    probs={"positive": 1.0},
                    p_top=1.0,
                    p_critical=1.0,
                    p_danger=1.0,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    def override_get_session():
        session = testing_session()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/axis-scores/margin-distribution",
        params={"axis_name": "test-axis", "limit": 100},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert sum(item["count"] for item in payload["bands"]) == payload["total_rows"]
    assert next(
        item["count"] for item in payload["bands"] if item["band"] == "unrankable"
    ) == 1
    assert abs(payload["mean_margin"] - ((0.7 + 0.1 + 0.3) / 3)) <= 0.001

    print("PASS")