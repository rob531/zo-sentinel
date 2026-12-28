"""logic.py -- cadence job run duration aggregation over the real app models."""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def get_job_duration_stats(db: Session) -> List[Dict[str, object]]:
    """Return run counts, durations, failure share, and rows affected per job."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
        )
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}

    for job, status, started_at, finished_at, rows_affected in rows:
        job_name = job or "unknown"
        group = grouped.setdefault(
            job_name,
            {
                "runs": 0,
                "durations": [],
                "failed": 0,
                "total_rows_affected": 0,
            },
        )

        group["runs"] = int(group["runs"]) + 1

        normalized_status = str(status or "").strip().lower()
        if normalized_status in {"failed", "failure"}:
            group["failed"] = int(group["failed"]) + 1

        if rows_affected is not None:
            group["total_rows_affected"] = (
                int(group["total_rows_affected"]) + int(rows_affected)
            )

        if started_at is not None and finished_at is not None:
            duration = (finished_at - started_at).total_seconds()
            group["durations"].append(float(duration))

    output: List[Dict[str, object]] = []
    for job_name in sorted(grouped):
        group = grouped[job_name]
        durations = group["durations"]
        runs = int(group["runs"])
        output.append(
            {
                "job": job_name,
                "runs": runs,
                "avg_duration_seconds": (
                    sum(durations) / len(durations) if durations else None
                ),
                "max_duration_seconds": max(durations) if durations else None,
                "failure_share": (int(group["failed"]) / runs) if runs else 0.0,
                "total_rows_affected": int(group["total_rows_affected"]),
            }
        )

    return output


def get_job_durations(db: Session) -> List[Dict[str, object]]:
    return get_job_duration_stats(db)


def get_job_run_durations(db: Session) -> List[Dict[str, object]]:
    return get_job_duration_stats(db)


def get_cadence_job_durations(db: Session) -> List[Dict[str, object]]:
    return get_job_duration_stats(db)


def compute_job_durations(db: Session) -> List[Dict[str, object]]:
    return get_job_duration_stats(db)


if __name__ == "__main__":
    from datetime import datetime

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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/cadence/jobs/duration")
    def duration_endpoint(db: Session = Depends(get_session)):
        return {"jobs": get_job_duration_stats(db)}

    base = datetime(2025, 1, 1, 12, 0, 0)
    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="batch",
                    status="success",
                    started_at=base,
                    finished_at=base + __import__("datetime").timedelta(seconds=10),
                    rows_affected=1,
                ),
                CadenceJobRun(
                    job="batch",
                    status="failed",
                    started_at=base,
                    finished_at=base + __import__("datetime").timedelta(seconds=20),
                    rows_affected=2,
                ),
                CadenceJobRun(
                    job="batch",
                    status="success",
                    started_at=base,
                    finished_at=base + __import__("datetime").timedelta(seconds=30),
                    rows_affected=3,
                ),
                CadenceJobRun(
                    job="single",
                    status="success",
                    started_at=base,
                    finished_at=base + __import__("datetime").timedelta(seconds=60),
                    rows_affected=4,
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/cadence/jobs/duration")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["jobs"]) == 2
        single = next(item for item in payload["jobs"] if item["job"] == "single")
        assert single["avg_duration_seconds"] == 60.0
        assert single["max_duration_seconds"] == 60.0
        assert single["runs"] == 1
        assert single["failure_share"] == 0.0
        assert single["total_rows_affected"] == 4

    print("PASS")