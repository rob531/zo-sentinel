"""HTTP surface for the cadence job status distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import job_status_distribution

router = APIRouter(prefix="/api", tags=["cadence"])


class JobStatusDistributionResponse(BaseModel):
    total: int
    by_status: dict[str, int]
    by_job: dict[str, dict[str, int]]


@router.get(
    "/cadence/job-status-distribution",
    response_model=JobStatusDistributionResponse,
)
def get_job_status_distribution(
    db: Session = Depends(get_session),
) -> JobStatusDistributionResponse:
    distribution = job_status_distribution(db)
    return JobStatusDistributionResponse(
        total=sum(distribution["by_status"].values()),
        by_status=distribution["by_status"],
        by_job=distribution["by_job"],
    )


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import CadenceJobRun

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="example-job",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                ),
                CadenceJobRun(
                    job="example-job",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                ),
                CadenceJobRun(
                    job="other-job",
                    status="failed",
                    started_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/cadence/job-status-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["by_status"]["success"] == 2
    print("PASS")