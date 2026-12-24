"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_job_duration

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class JobDuration(BaseModel):
    job: str
    runs: int
    failures: int
    avg_seconds: float
    p95_seconds: float
    max_seconds: float


class JobDurationResponse(BaseModel):
    generated_at: str
    job_count: int
    jobs: list[JobDuration]


@router.get("/job-duration", response_model=JobDurationResponse)
def get_job_duration(db: Session = Depends(get_session)) -> JobDurationResponse:
    jobs = compute_job_duration(db)
    return JobDurationResponse(
        generated_at=datetime.now(timezone.utc).isoformat(),
        job_count=len(jobs),
        jobs=jobs,
    )


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import CadenceJobRun

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_db = TestSession()
    started = datetime(2024, 1, 1, tzinfo=timezone.utc)
    test_db.add_all(
        [
            CadenceJobRun(
                job="seeded-job",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=2),
                rows_affected=1,
                detail="first",
            ),
            CadenceJobRun(
                job="seeded-job",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=4),
                rows_affected=2,
                detail="second",
            ),
            CadenceJobRun(
                job="failed-job",
                status="failed",
                started_at=started,
                finished_at=started + timedelta(seconds=1),
                rows_affected=0,
                detail="failure",
            ),
            CadenceJobRun(
                job="failed-job",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=3),
                rows_affected=1,
                detail="third",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get("/api/cadence/job-duration")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    assert payload["job_count"] == 2
    failed_job = next(job for job in payload["jobs"] if job["job"] == "failed-job")
    assert failed_job["failures"] == 1
    seeded_job = next(job for job in payload["jobs"] if job["job"] == "seeded-job")
    assert seeded_job["avg_seconds"] == 3.0
    print("PASS")