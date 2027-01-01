"""logic.py -- cadence job duration computation over the real application database."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _duration_seconds(started_at: datetime, finished_at: datetime) -> float:
    """Return the wall-clock duration between two timestamps in seconds."""
    return (finished_at - started_at).total_seconds()


def _percentile(values: Iterable[float], percentile: float) -> float:
    """Compute a nearest-rank percentile from an unsorted iterable."""
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return 0.0
    rank = max(1, int((percentile * len(ordered) + 0.9999999999999999)))
    return ordered[min(rank, len(ordered)) - 1]


def compute_cadence_job_duration_p95(db: Session) -> List[Dict[str, object]]:
    """Compute duration statistics for cadence jobs grouped by job and status."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
        ).where(
            CadenceJobRun.started_at.is_not(None),
            CadenceJobRun.finished_at.is_not(None),
        )
    ).all()

    grouped: Dict[Tuple[str, str], List[float]] = {}
    for job, status, started_at, finished_at in rows:
        if started_at is None or finished_at is None:
            continue
        key = (str(job), str(status))
        grouped.setdefault(key, []).append(_duration_seconds(started_at, finished_at))

    results: List[Dict[str, object]] = []
    for (job, status), durations in grouped.items():
        results.append(
            {
                "job": job,
                "status": status,
                "n": len(durations),
                "p50_seconds": _percentile(durations, 0.50),
                "p95_seconds": _percentile(durations, 0.95),
                "max_seconds": max(durations),
            }
        )

    results.sort(
        key=lambda item: (
            -float(item["p95_seconds"]),
            str(item["job"]),
            str(item["status"]),
        )
    )
    return results


# Descriptive aliases retained for thin routers that use a conventional service name.
get_cadence_job_duration_p95 = compute_cadence_job_duration_p95
compute_job_duration_metrics = compute_cadence_job_duration_p95
get_cadence_job_duration_metrics = compute_cadence_job_duration_p95
get_duration_metrics = compute_cadence_job_duration_p95


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI, Depends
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
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    base = datetime(2024, 1, 1, 12, 0, 0)
    db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="success",
                started_at=base,
                finished_at=base + timedelta(seconds=10),
                rows_affected=10,
                detail="first",
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="success",
                started_at=base + timedelta(minutes=5),
                finished_at=base + timedelta(minutes=5, seconds=20),
                rows_affected=20,
                detail="second",
            ),
            CadenceJobRun(
                id=3,
                job="beta",
                status="failure",
                started_at=base,
                finished_at=base + timedelta(seconds=30),
                rows_affected=0,
                detail="failed",
            ),
            CadenceJobRun(
                id=4,
                job="gamma",
                status="success",
                started_at=base,
                finished_at=base + timedelta(seconds=5),
                rows_affected=5,
                detail="complete",
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = lambda: db

    @that_app.get("/api/cadence/jobs/duration")
    def cadence_job_duration_route(session: Session = Depends(get_session)):
        return {"generated_at": base.isoformat(), "jobs": compute_cadence_job_duration_p95(session)}

    response = TestClient(that_app).get("/api/cadence/jobs/duration")
    assert response.status_code == 200
    payload = response.json()
    assert payload["jobs"]
    assert {item["job"]: item["n"] for item in payload["jobs"]} == {
        "alpha": 2,
        "beta": 1,
        "gamma": 1,
    }
    assert all(item["p95_seconds"] >= item["p50_seconds"] for item in payload["jobs"])
    print("PASS")