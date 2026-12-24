"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from fastapi import APIRouter, Depends, FastAPI, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def compute_cadence_job_duration_mix(db_session: Session, days: int) -> dict:
    """Summarise cadence job runs recorded during the requested time window."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    runs = db_session.execute(
        select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    ).scalars().all()

    status_counts: Dict[str, int] = {}
    jobs: Dict[str, Dict[str, object]] = {}
    incomplete_runs = 0

    for run in runs:
        status = str(run.status or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1

        job_name = str(run.job or "unknown")
        if job_name not in jobs:
            jobs[job_name] = {
                "runs": 0,
                "failed": 0,
                "rows_affected": 0,
                "total_duration": 0.0,
                "max_duration": 0.0,
            }

        job = jobs[job_name]
        job["runs"] = int(job["runs"]) + 1
        if status.lower() == "failed":
            job["failed"] = int(job["failed"]) + 1
        job["rows_affected"] = int(job["rows_affected"]) + int(run.rows_affected or 0)

        if run.finished_at is None:
            incomplete_runs += 1
            duration = 0.0
        else:
            started_at = _naive_utc(run.started_at)
            finished_at = _naive_utc(run.finished_at)
            duration = max(0.0, (finished_at - started_at).total_seconds())

        job["total_duration"] = float(job["total_duration"]) + duration
        job["max_duration"] = max(float(job["max_duration"]), duration)

    job_output = []
    for job_name, job in jobs.items():
        runs_count = int(job["runs"])
        total_duration = float(job["total_duration"])
        job_output.append(
            {
                "job": job_name,
                "runs": runs_count,
                "failed": int(job["failed"]),
                "rows_affected": int(job["rows_affected"]),
                "avg_duration_seconds": round(
                    total_duration / runs_count if runs_count else 0.0, 3
                ),
                "max_duration_seconds": round(float(job["max_duration"]), 3),
                "_total_duration": total_duration,
            }
        )

    job_output.sort(key=lambda item: (-float(item["_total_duration"]), item["job"]))
    for item in job_output:
        item.pop("_total_duration", None)

    return {
        "window_days": int(days),
        "total_runs": len(runs),
        "incomplete_runs": incomplete_runs,
        "by_status": [
            {"status": status, "count": count}
            for status, count in sorted(status_counts.items())
        ],
        "jobs": job_output,
    }


router = APIRouter(prefix="/api")


@router.get("/cadence/job-duration-mix")
def cadence_job_duration_mix(
    days: int = Query(7, ge=1),
    db_session: Session = Depends(get_session),
) -> dict:
    return compute_cadence_job_duration_mix(db_session, days)


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    test_session = session_factory()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    test_session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=1),
                rows_affected=10,
                detail=None,
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="success",
                started_at=now - timedelta(hours=3),
                finished_at=now - timedelta(hours=2),
                rows_affected=5,
                detail=None,
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="failed",
                started_at=now - timedelta(hours=4),
                finished_at=now - timedelta(hours=3),
                rows_affected=2,
                detail=None,
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="success",
                started_at=now - timedelta(hours=1),
                finished_at=None,
                rows_affected=0,
                detail=None,
            ),
        ]
    )
    test_session.commit()

    def override_session():
        return test_session

    that_app.dependency_overrides[get_session] = override_session
    response = TestClient(that_app).get("/api/cadence/job-duration-mix?days=7")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_runs"] == 4
    assert any(
        item["status"] == "failed" and item["count"] == 1
        for item in payload["by_status"]
    )
    assert payload["incomplete_runs"] == 1
    assert payload["jobs"][0]["rows_affected"] == 15
    assert payload["jobs"][0]["avg_duration_seconds"] > 0
    print("PASS")