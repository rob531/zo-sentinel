"""logic.py -- cadence job run status distribution data and computation layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import get_session
from app.models import CadenceJobRun


def _normalise_days(days: int | None) -> int:
    try:
        value = int(days) if days is not None else 30
    except (TypeError, ValueError):
        value = 30
    return max(1, min(value, 365))


def get_status_distribution(
    db: Session, days: int | None = 30
) -> Dict[str, Any]:
    """Return cadence job run status counts and aggregates for a time window."""
    window_days = _normalise_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)

    total_runs = int(
        db.execute(
            select(func.count(CadenceJobRun.id)).where(
                CadenceJobRun.started_at >= cutoff
            )
        ).scalar_one()
    )

    status_rows = db.execute(
        select(CadenceJobRun.status, func.count(CadenceJobRun.id))
        .where(CadenceJobRun.started_at >= cutoff)
        .group_by(CadenceJobRun.status)
        .order_by(CadenceJobRun.status)
    ).all()

    by_status = [
        {"status": status, "count": int(count)}
        for status, count in status_rows
    ]

    job_rows = db.execute(
        select(
            CadenceJobRun.job,
            func.count(CadenceJobRun.id),
            func.sum(
                case(
                    (func.lower(CadenceJobRun.status) == "success", 1),
                    else_=0,
                )
            ),
            func.sum(
                case(
                    (func.lower(CadenceJobRun.status) == "failed", 1),
                    else_=0,
                )
            ),
            func.max(CadenceJobRun.started_at),
            func.avg(CadenceJobRun.rows_affected),
        )
        .where(CadenceJobRun.started_at >= cutoff)
        .group_by(CadenceJobRun.job)
        .order_by(CadenceJobRun.job)
    ).all()

    by_job = [
        {
            "job": job,
            "total": int(total),
            "success": int(success or 0),
            "failed": int(failed or 0),
            "last_run_at": last_run_at,
            "mean_rows_affected": float(mean_rows_affected or 0),
        }
        for job, total, success, failed, last_run_at, mean_rows_affected in job_rows
    ]

    failed_runs = sum(item["failed"] for item in by_job)
    failure_rate = float(failed_runs / total_runs) if total_runs else 0.0

    return {
        "total_runs": total_runs,
        "by_status": by_status,
        "by_job": by_job,
        "failure_rate": failure_rate,
    }


def status_distribution(
    db: Session, days: int | None = 30
) -> Dict[str, Any]:
    """Compatibility wrapper for the service computation."""
    return get_status_distribution(db, days)


def compute_status_distribution(
    db: Session, days: int | None = 30
) -> Dict[str, Any]:
    """Compatibility wrapper for the service computation."""
    return get_status_distribution(db, days)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/cadence/jobs/status-distribution")
    def status_distribution_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return get_status_distribution(db, days)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        for index in range(8):
            session.add(
                CadenceJobRun(
                    job="job-a" if index < 4 else "job-b",
                    status="success" if index < 5 else "failed",
                    started_at=now - timedelta(minutes=index),
                    finished_at=now - timedelta(minutes=index) + timedelta(seconds=1),
                    rows_affected=index,
                    detail="self-test",
                )
            )
        session.commit()

    from fastapi.testclient import TestClient

    with TestClient(local_app) as client:
        response = client.get("/api/cadence/jobs/status-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_runs"] == 8
        assert sum(item["success"] for item in payload["by_job"]) == 5
        assert sum(item["failed"] for item in payload["by_job"]) == 3
        assert 0.0 <= payload["failure_rate"] <= 1.0

    print("PASS")