"""Logic for cadence job duration summaries."""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _percentile(values: List[float], percentile: float) -> float:
    """Return a nearest-rank percentile without external dependencies."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, ceil(percentile * len(ordered)) - 1))
    return float(ordered[rank])


def compute_job_duration(conn: Session) -> List[Dict[str, Any]]:
    """Summarize cadence job run durations from the real ORM model."""
    rows = conn.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for job, status, started_at, finished_at in rows:
        name = str(job)
        item = grouped.setdefault(
            name,
            {"runs": 0, "failures": 0, "durations": []},
        )
        item["runs"] += 1
        if status is not None and "fail" in str(status).lower():
            item["failures"] += 1

        if started_at is None or finished_at is None:
            continue
        duration = (finished_at - started_at).total_seconds()
        item["durations"].append(float(duration))

    output: List[Dict[str, Any]] = []
    for name, item in grouped.items():
        durations = item["durations"]
        average = sum(durations) / len(durations) if durations else 0.0
        output.append(
            {
                "job": name,
                "runs": int(item["runs"]),
                "failures": int(item["failures"]),
                "avg_seconds": float(average),
                "p95_seconds": _percentile(durations, 0.95),
                "max_seconds": float(max(durations)) if durations else 0.0,
            }
        )

    output.sort(key=lambda item: item["avg_seconds"], reverse=True)
    return output


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    class JobDurationItem(BaseModel):
        job: str
        runs: int
        failures: int
        avg_seconds: float
        p95_seconds: float
        max_seconds: float

    class JobDurationResponse(BaseModel):
        generated_at: str
        job_count: int
        jobs: List[JobDurationItem]

    local_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(local_engine)
    local_session = sessionmaker(bind=local_engine, expire_on_commit=False)

    def override_get_session():
        with local_session() as session:
            yield session

    local_app = FastAPI()

    @local_app.get(
        "/api/cadence/job-duration",
        response_model=JobDurationResponse,
    )
    def cadence_job_duration(conn: Session = Depends(get_session)):
        jobs = compute_job_duration(conn)
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "job_count": len(jobs),
            "jobs": jobs,
        }

    local_app.dependency_overrides[get_session] = override_get_session

    with local_session() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="job-a",
                    status="success",
                    started_at=datetime(2025, 1, 1, 0, 0, 0),
                    finished_at=datetime(2025, 1, 1, 0, 0, 10),
                    rows_affected=1,
                    detail=None,
                ),
                CadenceJobRun(
                    job="job-a",
                    status="success",
                    started_at=datetime(2025, 1, 1, 1, 0, 0),
                    finished_at=datetime(2025, 1, 1, 1, 0, 20),
                    rows_affected=1,
                    detail=None,
                ),
                CadenceJobRun(
                    job="job-b",
                    status="success",
                    started_at=datetime(2025, 1, 1, 2, 0, 0),
                    finished_at=datetime(2025, 1, 1, 2, 0, 5),
                    rows_affected=1,
                    detail=None,
                ),
                CadenceJobRun(
                    job="job-b",
                    status="failed",
                    started_at=datetime(2025, 1, 1, 3, 0, 0),
                    finished_at=datetime(2025, 1, 1, 3, 0, 30),
                    rows_affected=0,
                    detail="test failure",
                ),
            ]
        )
        session.commit()

    response = TestClient(local_app).get("/api/cadence/job-duration")
    assert response.status_code == 200
    payload = response.json()
    assert payload["job_count"] == 2
    assert len(payload["jobs"]) == 2
    jobs = {item["job"]: item for item in payload["jobs"]}
    assert jobs["job-b"]["failures"] == 1
    assert jobs["job-a"]["avg_seconds"] == 15.0
    assert jobs["job-b"]["avg_seconds"] == 17.5
    print("PASS")