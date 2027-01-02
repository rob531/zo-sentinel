"""logic.py -- cadence job latency data and computation layer."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


class JobLatency(BaseModel):
    job: str
    run_count: int
    success_count: int
    failure_count: int
    incomplete_count: int
    median_seconds: float
    p95_seconds: float
    max_seconds: float


class LatencyResponse(BaseModel):
    jobs: List[JobLatency]
    sample_size: int


def _percentile(values: List[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _duration_seconds(started_at: datetime, finished_at: datetime) -> float:
    return float((finished_at - started_at).total_seconds())


def get_latency_rollup(
    db: Session,
    job: Optional[str] = None,
    limit: int = 50,
) -> LatencyResponse:
    """Return a per-job latency rollup for the most recent job runs."""
    limit = max(1, min(int(limit), 200))
    statement = select(CadenceJobRun)
    if job is not None:
        statement = statement.where(CadenceJobRun.job == job)
    statement = statement.order_by(CadenceJobRun.started_at.desc()).limit(limit)

    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        duration_expression = func.extract(
            "epoch",
            CadenceJobRun.finished_at - CadenceJobRun.started_at,
        ).label("duration_seconds")
        rows = db.execute(
            select(CadenceJobRun, duration_expression)
        ).all()
    else:
        rows = [(run, None) for run in db.execute(statement).scalars().all()]

    groups: Dict[str, Dict[str, object]] = {}
    for run, sql_duration in rows:
        group = groups.setdefault(
            run.job,
            {
                "run_count": 0,
                "success_count": 0,
                "failure_count": 0,
                "incomplete_count": 0,
                "durations": [],
            },
        )
        group["run_count"] = int(group["run_count"]) + 1
        status = (run.status or "").strip().lower()
        if status in {"success", "succeeded", "completed", "complete", "ok", "passed"}:
            group["success_count"] = int(group["success_count"]) + 1
        elif status in {"failed", "failure", "error", "errored"}:
            group["failure_count"] = int(group["failure_count"]) + 1

        if run.finished_at is None:
            group["incomplete_count"] = int(group["incomplete_count"]) + 1
            continue

        duration = sql_duration
        if duration is None:
            duration = _duration_seconds(run.started_at, run.finished_at)
        group["durations"].append(float(duration))

    jobs: List[JobLatency] = []
    for name, group in groups.items():
        durations = list(group["durations"])
        jobs.append(
            JobLatency(
                job=name,
                run_count=int(group["run_count"]),
                success_count=int(group["success_count"]),
                failure_count=int(group["failure_count"]),
                incomplete_count=int(group["incomplete_count"]),
                median_seconds=_percentile(durations, 0.50),
                p95_seconds=_percentile(durations, 0.95),
                max_seconds=max(durations) if durations else 0.0,
            )
        )

    return LatencyResponse(jobs=jobs, sample_size=len(rows))


def latency_rollup(
    db: Session,
    job: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, object]:
    """Compatibility wrapper returning the API response as a plain mapping."""
    return get_latency_rollup(db, job=job, limit=limit).model_dump()


if __name__ == "__main__":
    from datetime import datetime

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="daily-import",
                    status="success",
                    started_at=datetime(2025, 1, 1, 0, 0, 0),
                    finished_at=datetime(2025, 1, 1, 0, 0, 2),
                    rows_affected=10,
                    detail="ok",
                ),
                CadenceJobRun(
                    id=2,
                    job="daily-import",
                    status="failed",
                    started_at=datetime(2025, 1, 1, 1, 0, 0),
                    finished_at=datetime(2025, 1, 1, 1, 0, 4),
                    rows_affected=0,
                    detail="failed",
                ),
                CadenceJobRun(
                    id=3,
                    job="daily-import",
                    status="success",
                    started_at=datetime(2025, 1, 1, 2, 0, 0),
                    finished_at=None,
                    rows_affected=0,
                    detail="incomplete",
                ),
                CadenceJobRun(
                    id=4,
                    job="hourly-export",
                    status="success",
                    started_at=datetime(2025, 1, 1, 3, 0, 0),
                    finished_at=datetime(2025, 1, 1, 3, 0, 1),
                    rows_affected=5,
                    detail="ok",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    application = FastAPI()
    application.dependency_overrides[get_session] = override_get_session

    @application.get("/api/cadence/jobs/latency")
    def latency_endpoint(
        job: Optional[str] = Query(default=None),
        limit: int = Query(default=50),
        session: Session = Depends(get_session),
    ):
        return get_latency_rollup(session, job=job, limit=limit).model_dump()

    client = TestClient(application)
    response = client.get("/api/cadence/jobs/latency")
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload["jobs"], list)
    assert len(payload["jobs"]) == 2
    failed_job = next(item for item in payload["jobs"] if item["job"] == "daily-import")
    assert failed_job["failure_count"] == 1
    assert isinstance(failed_job["median_seconds"], float)
    assert failed_job["median_seconds"] >= 0
    print("PASS")