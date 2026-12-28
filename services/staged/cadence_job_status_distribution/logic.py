"""Logic for cadence job status distribution reporting."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


class StatusCount(BaseModel):
    status: str
    count: int


class JobStatusDistribution(BaseModel):
    job: str
    total: int
    failed: int
    failure_rate: float
    mean_rows_affected: float


class CadenceStatusDistributionResponse(BaseModel):
    days: int
    total_runs: int
    by_status: List[StatusCount]
    by_job: List[JobStatusDistribution]


def get_cadence_status_distribution(
    db: Session, days: int = 30
) -> Dict[str, object]:
    """Aggregate cadence job run health for the requested time window."""
    window_days = max(0, int(days))
    cutoff = datetime.now() - timedelta(days=window_days)

    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.rows_affected,
        ).where(CadenceJobRun.started_at >= cutoff)
    ).all()

    status_counts: Dict[str, int] = {}
    jobs: Dict[str, Dict[str, object]] = {}

    for job, status, rows_affected in rows:
        job_name = job or "unknown"
        status_name = status or "unknown"

        status_counts[status_name] = status_counts.get(status_name, 0) + 1

        if job_name not in jobs:
            jobs[job_name] = {
                "total": 0,
                "failed": 0,
                "rows_affected": [],
            }

        job_data = jobs[job_name]
        job_data["total"] = int(job_data["total"]) + 1

        if status_name.lower() in ("failed", "error"):
            job_data["failed"] = int(job_data["failed"]) + 1

        if rows_affected is not None:
            job_data["rows_affected"].append(rows_affected)

    by_status = [
        {"status": status, "count": count}
        for status, count in sorted(status_counts.items())
    ]

    by_job: List[Dict[str, object]] = []
    for job_name in sorted(jobs):
        job_data = jobs[job_name]
        total = int(job_data["total"])
        failed = int(job_data["failed"])
        affected_values = job_data["rows_affected"]
        mean_rows_affected = (
            float(sum(affected_values) / len(affected_values))
            if affected_values
            else 0.0
        )

        by_job.append(
            {
                "job": job_name,
                "total": total,
                "failed": failed,
                "failure_rate": float(failed / total) if total else 0.0,
                "mean_rows_affected": mean_rows_affected,
            }
        )

    return {
        "days": window_days,
        "total_runs": sum(status_counts.values()),
        "by_status": by_status,
        "by_job": by_job,
    }


def get_status_distribution(
    db: Session, days: int = 30
) -> Dict[str, object]:
    """Backward-compatible short name for the distribution query."""
    return get_cadence_status_distribution(db, days)


def build_status_distribution(
    db: Session, days: int = 30
) -> Dict[str, object]:
    """Build the cadence status distribution response payload."""
    return get_cadence_status_distribution(db, days)


if __name__ == "__main__":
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
    CadenceJobRun.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    now = datetime.now()
    test_rows = [
        CadenceJobRun(
            job="alpha",
            status="success",
            started_at=now - timedelta(days=1),
            finished_at=now - timedelta(days=1),
            rows_affected=10,
            detail="ok",
        ),
        CadenceJobRun(
            job="alpha",
            status="failed",
            started_at=now - timedelta(days=2),
            finished_at=now - timedelta(days=2),
            rows_affected=0,
            detail="failed",
        ),
        CadenceJobRun(
            job="alpha",
            status="success",
            started_at=now - timedelta(days=3),
            finished_at=now - timedelta(days=3),
            rows_affected=20,
            detail="ok",
        ),
        CadenceJobRun(
            job="beta",
            status="error",
            started_at=now - timedelta(days=4),
            finished_at=now - timedelta(days=4),
            rows_affected=0,
            detail="error",
        ),
        CadenceJobRun(
            job="beta",
            status="success",
            started_at=now - timedelta(days=5),
            finished_at=now - timedelta(days=5),
            rows_affected=30,
            detail="ok",
        ),
        CadenceJobRun(
            job="beta",
            status="success",
            started_at=now - timedelta(days=6),
            finished_at=now - timedelta(days=6),
            rows_affected=40,
            detail="ok",
        ),
    ]
    test_db.add_all(test_rows)
    test_db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get(
        "/api/cadence/status-distribution",
        response_model=CadenceStatusDistributionResponse,
    )
    def cadence_status_distribution(days: int = 30):
        return get_cadence_status_distribution(test_db, days)

    response = TestClient(test_app).get(
        "/api/cadence/status-distribution", params={"days": 30}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_runs"] == 6
    assert next(
        item["count"]
        for item in payload["by_status"]
        if item["status"] == "failed"
    ) == 1
    assert any(item["failure_rate"] > 0 for item in payload["by_job"])
    print("PASS")
    test_db.close()
    test_engine.dispose()