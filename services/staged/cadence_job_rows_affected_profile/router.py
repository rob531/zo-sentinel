"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import compute_rows_affected_profile

router = APIRouter(prefix="/api/cadence/jobs", tags=["cadence"])


class JobRowsAffected(BaseModel):
    job: str
    runs: int
    status_counts: dict[str, int]
    total_rows_affected: int
    avg_rows_affected: float
    max_rows_affected: int


class RowsAffectedResponse(BaseModel):
    jobs: list[JobRowsAffected]


@router.get("/rows-affected", response_model=RowsAffectedResponse)
def get_rows_affected_profile(
    db: Session = Depends(get_session),
) -> RowsAffectedResponse:
    runs = db.scalars(select(CadenceJobRun)).all()
    rows = [
        {
            "id": run.id,
            "job": run.job,
            "status": run.status,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "rows_affected": run.rows_affected,
            "detail": run.detail,
        }
        for run in runs
    ]
    profile = compute_rows_affected_profile(rows)
    return RowsAffectedResponse(**profile)


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="scoring",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    finished_at=None,
                    rows_affected=7,
                    detail=None,
                ),
                CadenceJobRun(
                    id=2,
                    job="scoring",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    finished_at=None,
                    rows_affected=3,
                    detail=None,
                ),
                CadenceJobRun(
                    id=3,
                    job="ingest",
                    status="success",
                    started_at=datetime.now(timezone.utc),
                    finished_at=None,
                    rows_affected=5,
                    detail=None,
                ),
                CadenceJobRun(
                    id=4,
                    job="ingest",
                    status="failed",
                    started_at=datetime.now(timezone.utc),
                    finished_at=None,
                    rows_affected=None,
                    detail=None,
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
        response = client.get("/api/cadence/jobs/rows-affected")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["jobs"]) == 2
        assert payload["jobs"][0]["job"] == "scoring"
        assert payload["jobs"][0]["total_rows_affected"] == 10

    print("PASS")