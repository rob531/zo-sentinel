"""HTTP surface for cadence job status breakdowns."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import cadence_job_status_breakdown

router = APIRouter(prefix="/api", tags=["cadence"])


class JobStatusBreakdown(BaseModel):
    job: str
    status_counts: dict[str, int]
    runs: int
    rows_affected_total: int
    last_started_at: datetime | None = None
    last_finished_at: datetime | None = None


class BreakdownTotals(BaseModel):
    jobs: int
    runs: int
    by_status: dict[str, int]


class CadenceJobStatusBreakdownResponse(BaseModel):
    jobs: list[JobStatusBreakdown]
    totals: BreakdownTotals
    generated_at: datetime


@router.get(
    "/cadence/jobs/status",
    response_model=CadenceJobStatusBreakdownResponse,
)
def get_cadence_job_status_breakdown(
    db: Session = Depends(get_session),
) -> CadenceJobStatusBreakdownResponse:
    return cadence_job_status_breakdown(db)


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
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="scan",
                    status="ok",
                    started_at=datetime(2024, 1, 1, 10, 0, 0),
                    finished_at=datetime(2024, 1, 1, 10, 1, 0),
                    rows_affected=5,
                ),
                CadenceJobRun(
                    job="scan",
                    status="ok",
                    started_at=datetime(2024, 1, 2, 10, 0, 0),
                    finished_at=datetime(2024, 1, 2, 10, 1, 0),
                    rows_affected=0,
                ),
                CadenceJobRun(
                    job="scan",
                    status="failed",
                    started_at=datetime(2024, 1, 3, 10, 0, 0),
                    finished_at=None,
                    rows_affected=0,
                ),
                CadenceJobRun(
                    job="score",
                    status="ok",
                    started_at=datetime(2024, 1, 4, 10, 0, 0),
                    finished_at=datetime(2024, 1, 4, 10, 1, 0),
                    rows_affected=0,
                ),
                CadenceJobRun(
                    job="score",
                    status="ok",
                    started_at=datetime(2024, 1, 5, 10, 0, 0),
                    finished_at=datetime(2024, 1, 5, 10, 1, 0),
                    rows_affected=0,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/cadence/jobs/status")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    scan = next(item for item in payload["jobs"] if item["job"] == "scan")
    assert scan["status_counts"] == {"ok": 2, "failed": 1}
    assert scan["rows_affected_total"] == 5
    print("PASS")