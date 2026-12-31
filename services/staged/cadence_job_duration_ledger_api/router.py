"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to the ledger
aggregation. Intra-service imports are RELATIVE (`from .logic import ...`) so
the module works identically at services.staged.<name> and services.active.<name>
-- promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

try:  # pragma: no cover - sibling module when present
    from .logic import job_duration_ledger
except ImportError:  # pragma: no cover - single-file build
    job_duration_ledger = None  # type: ignore[assignment]

router = APIRouter(prefix="/api/cadence/jobs", tags=["cadence"])


class JobDuration(BaseModel):
    job: str
    status: str
    last_started_at: Optional[datetime] = None
    last_finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    rows_affected: Optional[int] = None
    runs: int


class JobDurationResponse(BaseModel):
    count: int
    jobs: list[JobDuration]


def _elapsed_seconds(
    started_at: Optional[datetime], finished_at: Optional[datetime]
) -> Optional[float]:
    if started_at is None or finished_at is None:
        return None
    start, end = started_at, finished_at
    if (start.tzinfo is None) != (end.tzinfo is None):
        start = start.replace(tzinfo=None)
        end = end.replace(tzinfo=None)
    return (end - start).total_seconds()


def _ledger(
    db: Session, limit: int = 50, job: Optional[str] = None
) -> list[dict[str, Any]]:
    """Group cadence_job_runs by job using only the ledger columns."""
    stmt = select(
        CadenceJobRun.job,
        CadenceJobRun.status,
        CadenceJobRun.started_at,
        CadenceJobRun.finished_at,
        CadenceJobRun.rows_affected,
    ).order_by(CadenceJobRun.started_at.desc())
    if job:
        stmt = stmt.where(CadenceJobRun.job == job)

    rows = db.execute(stmt).all()

    order: list[str] = []
    groups: dict[str, dict[str, Any]] = {}
    for r_job, r_status, r_started, r_finished, r_rows in rows:
        name = r_job
        if name not in groups:
            order.append(name)
            groups[name] = {
                "job": name,
                "status": r_status,
                "last_started_at": r_started,
                "last_finished_at": r_finished,
                "duration_seconds": _elapsed_seconds(r_started, r_finished),
                "rows_affected": r_rows,
                "runs": 0,
            }
        groups[name]["runs"] += 1

    bounded = max(1, min(int(limit), 200))
    return [groups[name] for name in order[:bounded]]


def _normalise(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return dict(item)
    return {
        "job": getattr(item, "job", None),
        "status": getattr(item, "status", None),
        "last_started_at": getattr(item, "last_started_at", None),
        "last_finished_at": getattr(item, "last_finished_at", None),
        "duration_seconds": getattr(item, "duration_seconds", None),
        "rows_affected": getattr(item, "rows_affected", None),
        "runs": getattr(item, "runs", 0),
    }


@router.get("/duration", response_model=JobDurationResponse)
def get_job_durations(
    limit: int = Query(50, ge=1, le=200),
    job: Optional[str] = Query(None),
    db: Session = Depends(get_session),
) -> JobDurationResponse:
    if job_duration_ledger is not None:
        raw = job_duration_ledger(db, limit=limit, job=job)
    else:
        raw = _ledger(db, limit=limit, job=job)
    jobs = [JobDuration(**_normalise(item)) for item in (raw or [])]
    return JobDurationResponse(count=len(jobs), jobs=jobs)


def _self_test() -> None:
    from datetime import timedelta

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
    CadenceJobRun.__table__.create(engine, checkfirst=True)
    session = sessionmaker(bind=engine)()

    base = datetime(2024, 1, 1, 12, 0, 0)
    session.add(
        CadenceJobRun(
            job="alpha",
            status="succeeded",
            started_at=base,
            finished_at=base + timedelta(seconds=12),
            rows_affected=42,
            detail="ok",
        )
    )
    session.add(
        CadenceJobRun(
            job="beta",
            status="running",
            started_at=base + timedelta(seconds=1),
            finished_at=None,
            rows_affected=0,
            detail=None,
        )
    )
    session.add(
        CadenceJobRun(
            job="gamma",
            status="failed",
            started_at=base + timedelta(seconds=2),
            finished_at=base + timedelta(seconds=3),
            rows_affected=0,
            detail="boom",
        )
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(test_app)
    resp = client.get("/api/cadence/jobs/duration")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    by_job = {j["job"]: j for j in payload["jobs"]}

    assert set(by_job) == {"alpha", "beta", "gamma"}, by_job
    assert by_job["alpha"]["duration_seconds"] is not None
    assert by_job["alpha"]["duration_seconds"] == 12.0
    assert by_job["beta"]["duration_seconds"] is None
    assert by_job["beta"]["last_finished_at"] is None
    assert payload["count"] == 3
    assert all(j["runs"] == 1 for j in payload["jobs"])

    print("PASS")


if __name__ == "__main__":
    _self_test()