"""HTTP surface for cadence job rows-affected summaries."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rows_affected_summary

router = APIRouter(prefix="/api", tags=["cadence"])


class JobRowsAffectedSummary(BaseModel):
    job: str
    runs: int
    total_rows: int
    avg_rows: float
    max_rows: int
    empty_runs: int


class RowsAffectedSummaryResponse(BaseModel):
    jobs: list[JobRowsAffectedSummary]


@router.get(
    "/cadence/rows-affected-summary",
    response_model=RowsAffectedSummaryResponse,
)
def get_rows_affected_summary(
    db: Session = Depends(get_session),
) -> RowsAffectedSummaryResponse:
    summary = rows_affected_summary(db)
    jobs = summary["jobs"] if isinstance(summary, dict) else summary
    return RowsAffectedSummaryResponse(
        jobs=[JobRowsAffectedSummary(**job) for job in jobs]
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
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    with testing_session() as db:
        started_at = datetime.now(timezone.utc)
        db.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="seeded-job",
                    status="succeeded",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=2,
                    detail=None,
                ),
                CadenceJobRun(
                    id=2,
                    job="seeded-job",
                    status="succeeded",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=3,
                    detail=None,
                ),
                CadenceJobRun(
                    id=3,
                    job="other-job",
                    status="succeeded",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=None,
                    detail=None,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: testing_session()

    with TestClient(test_app) as client:
        response = client.get("/api/cadence/rows-affected-summary")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["jobs"]) == 2
        seeded = next(job for job in payload["jobs"] if job["job"] == "seeded-job")
        assert seeded["total_rows"] == 5

    print("PASS")