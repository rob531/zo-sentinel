"""HTTP surface for cadence job detail coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_detail_coverage

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class DetailCoverageJob(BaseModel):
    job: str
    runs: int
    with_detail: int


class DetailCoverageResponse(BaseModel):
    total: int
    with_detail: int
    without_detail: int
    coverage_pct: float
    jobs: list[DetailCoverageJob]


@router.get("/detail-coverage", response_model=DetailCoverageResponse)
def get_detail_coverage(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1),
) -> DetailCoverageResponse:
    coverage = compute_detail_coverage(db)
    coverage["jobs"] = coverage.get("jobs", [])[:limit]
    return DetailCoverageResponse(**coverage)


if __name__ == "__main__":
    from datetime import datetime, timezone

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

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="job-one",
                    status="completed",
                    started_at=datetime.now(timezone.utc),
                    detail={"result": "ok"},
                ),
                CadenceJobRun(
                    id=2,
                    job="job-one",
                    status="completed",
                    started_at=datetime.now(timezone.utc),
                    detail={"result": "ok"},
                ),
                CadenceJobRun(
                    id=3,
                    job="job-two",
                    status="completed",
                    started_at=datetime.now(timezone.utc),
                    detail=None,
                ),
                CadenceJobRun(
                    id=4,
                    job="job-two",
                    status="completed",
                    started_at=datetime.now(timezone.utc),
                    detail=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/cadence/detail-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["with_detail"] == 2
        assert payload["without_detail"] == 2
        assert payload["coverage_pct"] == 50.0

    print("PASS")