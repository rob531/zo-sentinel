"""Logic for rolling up recent cadence job failures."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def get_failure_rollup(db: Session, days: int = 7) -> List[Dict[str, Any]]:
    """Group recent cadence runs by job and summarize their failures."""
    if days < 1:
        raise ValueError("days must be at least 1")

    cutoff = datetime.utcnow() - timedelta(days=days)
    runs = db.execute(
        select(CadenceJobRun)
        .where(CadenceJobRun.started_at >= cutoff)
        .order_by(CadenceJobRun.started_at.desc())
    ).scalars().all()

    jobs: Dict[str, Dict[str, Any]] = {}
    for run in runs:
        summary = jobs.setdefault(
            run.job,
            {
                "job": run.job,
                "failed_runs": 0,
                "last_failed_at": None,
                "last_detail": None,
            },
        )
        if run.status != "success":
            summary["failed_runs"] += 1
            if summary["last_failed_at"] is None:
                summary["last_failed_at"] = run.started_at
                summary["last_detail"] = run.detail

    return sorted(jobs.values(), key=lambda item: item["job"])


get_cadence_failure_rollup = get_failure_rollup
get_cadence_job_failure_rollup = get_failure_rollup
get_cadence_job_failures = get_failure_rollup
get_failures = get_failure_rollup


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    with TestingSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="registry-sync",
                    status="failed",
                    started_at=now - timedelta(hours=3),
                    finished_at=now - timedelta(hours=3),
                    rows_affected=0,
                    detail={"error": "connection reset"},
                ),
                CadenceJobRun(
                    id=2,
                    job="registry-sync",
                    status="failed",
                    started_at=now - timedelta(hours=2),
                    finished_at=now - timedelta(hours=2),
                    rows_affected=0,
                    detail={"error": "timeout"},
                ),
                CadenceJobRun(
                    id=3,
                    job="registry-sync",
                    status="success",
                    started_at=now - timedelta(hours=1),
                    finished_at=now - timedelta(hours=1),
                    rows_affected=10,
                    detail={"message": "completed"},
                ),
                CadenceJobRun(
                    id=4,
                    job="advisory-refresh",
                    status="success",
                    started_at=now - timedelta(hours=1),
                    finished_at=now - timedelta(hours=1),
                    rows_affected=4,
                    detail={"message": "completed"},
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/cadence/failures")
    def cadence_failures(days: int = 7, db: Session = Depends(get_session)):
        return {"days": days, "jobs": get_failure_rollup(db, days)}

    test_app.dependency_overrides[get_session] = lambda: TestingSession()
    response = TestClient(test_app).get("/api/cadence/failures", params={"days": 7})

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    failed_job = next(
        item for item in payload["jobs"] if item["job"] == "registry-sync"
    )
    assert failed_job["failed_runs"] == 2
    print("PASS")