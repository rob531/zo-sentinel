"""HTTP surface for cadence job status rollups."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import compute_cadence_job_status_rollup

router = APIRouter(prefix="/api", tags=["cadence_job_runs_status_rollup_api"])


class JobStatusRollupRow(BaseModel):
    job: str
    status: str
    run_count: int
    rows_affected_sum: int
    last_started_at: str | None
    last_finished_at: str | None


class JobStatusRollupResponse(BaseModel):
    jobs: list[JobStatusRollupRow]


@router.get(
    "/cadence/jobs/status-rollup",
    response_model=JobStatusRollupResponse,
)
def get_cadence_job_status_rollup(
    db: Session = Depends(get_session),
) -> JobStatusRollupResponse:
    jobs = compute_cadence_job_status_rollup(db)
    return JobStatusRollupResponse(jobs=jobs)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    CadenceJobRun.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    started_at = datetime(2025, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    finished_at = datetime(2025, 1, 1, 12, 1, 0, tzinfo=timezone.utc)
    testing_session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="scan",
                status="ok",
                started_at=started_at,
                finished_at=finished_at,
                rows_affected=2,
            ),
            CadenceJobRun(
                id=2,
                job="scan",
                status="ok",
                started_at=started_at,
                finished_at=finished_at,
                rows_affected=3,
            ),
            CadenceJobRun(
                id=3,
                job="scan",
                status="failed",
                started_at=started_at,
                finished_at=finished_at,
                rows_affected=5,
            ),
            CadenceJobRun(
                id=4,
                job="ingest",
                status="ok",
                started_at=started_at,
                finished_at=finished_at,
                rows_affected=7,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    response = TestClient(test_app).get("/api/cadence/jobs/status-rollup")
    assert response.status_code == 200
    payload = response.json()
    jobs = payload["jobs"]
    assert len({row["job"] for row in jobs}) == 2
    scan_ok = next(
        row for row in jobs if row["job"] == "scan" and row["status"] == "ok"
    )
    assert scan_ok["run_count"] == 2
    assert scan_ok["rows_affected_sum"] == 5
    for row in jobs:
        assert set(row) == {
            "job",
            "status",
            "run_count",
            "rows_affected_sum",
            "last_started_at",
            "last_finished_at",
        }
    testing_session.close()
    print("PASS")