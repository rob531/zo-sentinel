"""logic.py -- cadence job status matrix (data/computation layer, one file).

Reads the REAL app.data layer (app.db / app.models); no inline or stub models.
Pure aggregation over a Session so the router stays thin and the contract can
exercise this directly.

Model names importable from app.models are FIXED (docs/SCHEMA_TRUTH.md).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


class StatusCount(BaseModel):
    status: str
    count: int


class JobStatusRow(BaseModel):
    job: str
    runs: int
    by_status: List[StatusCount]
    rows_affected_total: int
    rows_affected_avg: float
    last_started_at: str
    avg_duration_seconds: float


class JobStatusMatrix(BaseModel):
    total_runs: int
    jobs: List[JobStatusRow]


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def _duration_seconds(started_at: datetime, finished_at: datetime) -> float:
    start = started_at
    end = finished_at
    if (start.tzinfo is None) != (end.tzinfo is None):
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
    return (end - start).total_seconds()


def build_status_matrix(db: Session) -> JobStatusMatrix:
    """Aggregate cadence_job_runs by job. No writes; reads only the six columns."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
            CadenceJobRun.detail,
        )
    ).all()

    total_runs = len(rows)
    jobs: Dict[str, Dict[str, object]] = {}

    for job, status, started_at, finished_at, rows_affected, _detail in rows:
        job_name = job if job is not None else "unknown"
        entry = jobs.setdefault(
            job_name,
            {
                "runs": 0,
                "status_counts": {},
                "rows_affected_total": 0,
                "rows_affected_values": [],
                "durations": [],
                "last_started_at": None,
            },
        )
        entry["runs"] = int(entry["runs"]) + 1
        counts = entry["status_counts"]
        status_key = status if status is not None else "unknown"
        counts[status_key] = int(counts.get(status_key, 0)) + 1

        if rows_affected is not None:
            entry["rows_affected_total"] = int(entry["rows_affected_total"]) + int(rows_affected)
            entry["rows_affected_values"].append(int(rows_affected))

        if started_at is not None:
            current_last = entry["last_started_at"]
            if current_last is None or started_at > current_last:
                entry["last_started_at"] = started_at

        if started_at is not None and finished_at is not None:
            entry["durations"].append(_duration_seconds(started_at, finished_at))

    out: List[JobStatusRow] = []
    for job_name in sorted(jobs):
        entry = jobs[job_name]
        counts = entry["status_counts"]
        by_status = [
            StatusCount(status=status, count=count)
            for status, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        values = entry["rows_affected_values"]
        rows_total = int(entry["rows_affected_total"])
        rows_avg = (rows_total / len(values)) if values else 0.0
        durations = entry["durations"]
        duration_avg = (sum(durations) / len(durations)) if durations else 0.0
        out.append(
            JobStatusRow(
                job=job_name,
                runs=int(entry["runs"]),
                by_status=by_status,
                rows_affected_total=rows_total,
                rows_affected_avg=round(float(rows_avg), 6),
                last_started_at=_iso(entry["last_started_at"]) or "",
                avg_duration_seconds=round(float(duration_avg), 6),
            )
        )

    return JobStatusMatrix(total_runs=total_runs, jobs=out)


router = APIRouter(tags=["cadence"])


@router.get("/cadence/jobs/status-matrix", response_model=JobStatusMatrix)
@router.get("/api/cadence/jobs/status-matrix", response_model=JobStatusMatrix)
def cadence_job_status_matrix(
    db: Session = Depends(get_session),
) -> JobStatusMatrix:
    """Per-job health of the ingestion/scoring cadence."""
    return build_status_matrix(db)


def _self_test() -> None:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seeds = [
        ("score_import", "success", "2024-01-01T10:00:00", "2024-01-01T10:00:10", 5),
        ("score_import", "success", "2024-01-01T11:00:00", "2024-01-01T11:00:30", 7),
        ("score_import", "failed", "2024-01-01T12:00:00", "2024-01-01T12:00:05", 0),
        ("cve_link", "success", "2024-01-01T13:00:00", "2024-01-01T13:00:20", 3),
    ]
    with SessionLocal() as session:
        for job, status, started, finished, affected in seeds:
            session.add(
                CadenceJobRun(
                    job=job,
                    status=status,
                    started_at=datetime.fromisoformat(started),
                    finished_at=datetime.fromisoformat(finished),
                    rows_affected=affected,
                    detail="seed",
                )
            )
        session.commit()

    def _override_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_session] = _override_session

    client = TestClient(test_app)
    resp = client.get("/api/cadence/jobs/status-matrix")
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    assert payload["total_runs"] == 4, payload
    assert len(payload["jobs"]) == 2, payload

    by_job = {j["job"]: j for j in payload["jobs"]}
    score_import = by_job["score_import"]
    assert score_import["runs"] == 3, score_import
    statuses = {s["status"]: s["count"] for s in score_import["by_status"]}
    assert statuses.get("failed") == 1, score_import
    assert score_import["rows_affected_total"] == 12, score_import
    assert isinstance(score_import["avg_duration_seconds"], float)
    assert isinstance(score_import["last_started_at"], str)

    print("PASS")


if __name__ == "__main__":
    _self_test()