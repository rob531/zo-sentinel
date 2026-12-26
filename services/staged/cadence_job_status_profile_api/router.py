"""HTTP surface for cadence job status profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

try:
    from .logic import cadence_job_status_profile as _cadence_job_status_profile
except ImportError:
    try:
        from .logic import get_cadence_job_status_profile as _cadence_job_status_profile
    except ImportError:
        from .logic import job_status_profile as _cadence_job_status_profile

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class CadenceJobTotals(BaseModel):
    jobs: int
    runs: int
    failed_runs: int


class CadenceJobProfile(BaseModel):
    job: str
    runs: int
    by_status: dict[str, int]
    success_rate: float
    failed_runs: int
    rows_affected: int
    mean_duration_s: float
    median_duration_s: float


class CadenceJobStatusProfileResponse(BaseModel):
    totals: CadenceJobTotals
    jobs: list[CadenceJobProfile]


@router.get(
    "/job-status-profile",
    response_model=CadenceJobStatusProfileResponse,
)
def get_job_status_profile(
    db: Session = Depends(get_session),
) -> CadenceJobStatusProfileResponse:
    result = _cadence_job_status_profile(db)
    return CadenceJobStatusProfileResponse.model_validate(result)


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="nightly-load",
                    status="ok",
                    started_at=now,
                    finished_at=now + timedelta(seconds=10),
                    rows_affected=3,
                    detail="first run",
                ),
                CadenceJobRun(
                    job="nightly-load",
                    status="failed",
                    started_at=now,
                    finished_at=now + timedelta(seconds=10),
                    rows_affected=0,
                    detail="second run",
                ),
                CadenceJobRun(
                    job="hourly-export",
                    status="success",
                    started_at=now,
                    finished_at=now + timedelta(seconds=10),
                    rows_affected=5,
                    detail="first run",
                ),
                CadenceJobRun(
                    job="hourly-export",
                    status="error",
                    started_at=now,
                    finished_at=now + timedelta(seconds=10),
                    rows_affected=0,
                    detail="second run",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/cadence/job-status-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["jobs"] == 2
        assert payload["totals"]["runs"] == 4
        failing_job = next(
            job for job in payload["jobs"] if job["job"] == "nightly-load"
        )
        assert failing_job["success_rate"] == 0.5
        assert failing_job["failed_runs"] == 1
        assert failing_job["mean_duration_s"] == 10.0

    print("PASS")