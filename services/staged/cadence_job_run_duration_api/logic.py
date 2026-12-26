"""logic.py -- cadence job-run duration statistics over the real application database."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def _duration_seconds(started_at: datetime, finished_at: datetime) -> float:
    """Return the elapsed duration in seconds for two database timestamps."""
    if started_at.tzinfo is not None and finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=timezone.utc)
    elif started_at.tzinfo is None and finished_at.tzinfo is not None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    return (finished_at - started_at).total_seconds()


def job_run_duration_stats(db: Session) -> Dict[str, Any]:
    """Compute duration statistics for each cadence job."""
    rows = db.execute(select(CadenceJobRun)).scalars().all()

    grouped: Dict[str, List[CadenceJobRun]] = {}
    for row in rows:
        grouped.setdefault(row.job, []).append(row)

    jobs: List[Dict[str, Any]] = []
    for job, job_rows in sorted(grouped.items()):
        durations: List[float] = []
        completed = 0
        incomplete = 0
        rows_affected_total = 0

        for row in job_rows:
            if row.rows_affected is not None:
                rows_affected_total += int(row.rows_affected)
            if row.status in ("success", "completed"):
                completed += 1
            if row.started_at is None or row.finished_at is None:
                incomplete += 1
            else:
                durations.append(_duration_seconds(row.started_at, row.finished_at))

        ordered = sorted(durations)
        jobs.append(
            {
                "job": job,
                "total": len(job_rows),
                "completed": completed,
                "incomplete": incomplete,
                "min_seconds": min(ordered) if ordered else None,
                "median_seconds": median(ordered) if ordered else None,
                "max_seconds": max(ordered) if ordered else None,
                "mean_seconds": (sum(ordered) / len(ordered)) if ordered else None,
                "rows_affected_total": rows_affected_total,
            }
        )

    return {
        "jobs": jobs,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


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
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="example",
                    status="success",
                    started_at=datetime(2025, 1, 1, 0, 0, 0),
                    finished_at=datetime(2025, 1, 1, 0, 0, 10),
                    rows_affected=3,
                    detail="first",
                ),
                CadenceJobRun(
                    job="example",
                    status="success",
                    started_at=datetime(2025, 1, 1, 0, 1, 0),
                    finished_at=datetime(2025, 1, 1, 0, 1, 20),
                    rows_affected=4,
                    detail="second",
                ),
                CadenceJobRun(
                    job="example",
                    status="success",
                    started_at=datetime(2025, 1, 1, 0, 2, 0),
                    finished_at=datetime(2025, 1, 1, 0, 2, 30),
                    rows_affected=5,
                    detail="third",
                ),
            ]
        )
        session.commit()

    def override_session():
        with session_factory() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/cadence/job-run/duration")
    def duration_endpoint(db: Session = Depends(get_session)):
        return job_run_duration_stats(db)

    response = TestClient(that_app).get("/api/cadence/job-run/duration")
    assert response.status_code == 200
    payload = response.json()
    assert payload["jobs"][0]["median_seconds"] == 20
    assert payload["jobs"][0]["incomplete"] == 0
    assert payload["jobs"][0]["rows_affected_total"] == 12
    print("PASS")