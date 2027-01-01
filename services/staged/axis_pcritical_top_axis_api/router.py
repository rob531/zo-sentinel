"""HTTP surface for the axis p-critical top-axis service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import axis_pcritical_top_axis

router = APIRouter(prefix="/api", tags=["axis-pcritical-top-axis"])


class AxisPcriticalTopAxisItem(BaseModel):
    axis_name: str
    rows: int
    critical_top_count: int
    critical_top_share: float
    escalated_count: int
    mean_p_critical: float
    max_p_critical: float


class AxisPcriticalTopAxisTotals(BaseModel):
    rows: int
    escalated_rows: int


class AxisPcriticalTopAxisResponse(BaseModel):
    axes: list[AxisPcriticalTopAxisItem]
    totals: AxisPcriticalTopAxisTotals


@router.get(
    "/axis/p-critical-top-axis",
    response_model=AxisPcriticalTopAxisResponse,
)
def get_axis_pcritical_top_axis(
    db: Session = Depends(get_session),
) -> AxisPcriticalTopAxisResponse:
    payload = axis_pcritical_top_axis(db)
    return AxisPcriticalTopAxisResponse(**payload)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_db = TestSession()
    test_db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id=1,
                axis_name="overall_risk",
                model_version="test",
                p_critical=0.90,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=2,
                server_id=2,
                axis_name="auth_strength",
                model_version="test",
                p_critical=0.80,
                escalated=True,
            ),
            McpLlmAxisScore(
                id=3,
                server_id=3,
                axis_name="capability_breadth",
                model_version="test",
                p_critical=0.70,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=4,
                server_id=1,
                axis_name="data_sensitivity",
                model_version="test",
                p_critical=0.60,
                escalated=False,
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get("/api/axis/p-critical-top-axis")
    assert response.status_code == 200
    body = response.json()
    assert len(body["axes"]) == 4
    overall = next(
        axis for axis in body["axes"] if axis["axis_name"] == "overall_risk"
    )
    assert overall["critical_top_count"] == 1
    assert body["totals"]["rows"] == 4

    print("PASS")