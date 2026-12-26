"""HTTP surface for cadence job-run status distribution."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import get_job_run_status_distribution

router = APIRouter(
    prefix="/api/cadence/job-run-status-distribution",
    tags=["cadence"],
)


class JobStatusDistribution(BaseModel):
    job: str
    statuses: dict[str, int]
    runs: int
    avg_seconds: float
    rows_affected: int


class JobRunStatusDistributionResponse(BaseModel):
    jobs: list[JobStatusDistribution]
    total_runs: int


@router.get("", response_model=JobRunStatusDistributionResponse)
def get_job_run_status_distribution_response(
    db: Session = Depends(get_session),
) -> JobRunStatusDistributionResponse:
    result = get_job_run_status_distribution(db)

    if isinstance(result, dict):
        jobs = result.get("jobs", [])
        total_runs = result.get(
            "total_runs",
            sum(job.get("runs", 0) for job in jobs),
        )
    elif isinstance(result, tuple):
        jobs, total_runs = result
    else:
        jobs = result
        total_runs = sum(job.get("runs", 0) for job in jobs)

    return JobRunStatusDistributionResponse(
        jobs=[JobStatusDistribution.model_validate(job) for job in jobs],
        total_runs=total_runs,
    )


if __name__ == "__main__":
    from datetime import datetime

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

    testing_session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=datetime(2024, 1, 1, 0, 0, 0),
                finished_at=datetime(2024, 1, 1, 0, 0, 2),
                rows_affected=10,
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="failed",
                started_at=datetime(2024, 1, 1, 0, 1, 0),
                finished_at=datetime(2024, 1, 1, 0, 1, 3),
                rows_affected=0,
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="success",
                started_at=datetime(2024, 1, 1, 0, 2, 0),
                finished_at=datetime(2024, 1, 1, 0, 2, 1),
                rows_affected=5,
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="failed",
                started_at=datetime(2024, 1, 1, 0, 3, 0),
                finished_at=datetime(2024, 1, 1, 0, 3, 4),
                rows_affected=1,
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        return testing_session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/cadence/job-run-status-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["jobs"]) == 2
        assert sum(
            count
            for job in payload["jobs"]
            for count in job["statuses"].values()
        ) == 4
        assert all(isinstance(job["avg_seconds"], float) and job["avg_seconds"] >= 0 for job in payload["jobs"])
        assert payload["total_runs"] == 4

    print("PASS")