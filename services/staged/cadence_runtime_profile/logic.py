from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


_SUCCESS_STATUSES = {"ok", "success", "succeeded", "complete", "completed"}
_FAILURE_STATUSES = {"failed", "failure", "error", "errored"}


def _naive_utc(value: datetime) -> datetime:
    """Normalize datetimes for consistent SQLite and Postgres comparisons."""
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _duration_seconds(row: CadenceJobRun) -> Optional[float]:
    if row.started_at is None or row.finished_at is None:
        return None
    started = _naive_utc(row.started_at)
    finished = _naive_utc(row.finished_at)
    return max(0.0, (finished - started).total_seconds())


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def get_runtime_profile(
    db: Session,
    days: int = 30,
    job: Optional[str] = None,
) -> Dict[str, Any]:
    """Return cadence job run counts and duration statistics for a time window."""
    window_days = max(0, int(days))
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=window_days)

    rows = db.execute(select(CadenceJobRun)).scalars().all()
    selected = []
    for row in rows:
        if row.started_at is None:
            continue
        if _naive_utc(row.started_at) < cutoff:
            continue
        if job is not None and row.job != job:
            continue
        selected.append(row)

    grouped: Dict[str, List[CadenceJobRun]] = {}
    for row in selected:
        grouped.setdefault(str(row.job), []).append(row)

    jobs = []
    for name, job_rows in grouped.items():
        ok = 0
        failed = 0
        durations: List[float] = []
        rows_affected_total = 0

        for row in job_rows:
            status = str(row.status or "").strip().lower()
            if status in _FAILURE_STATUSES:
                failed += 1
            elif status in _SUCCESS_STATUSES:
                ok += 1

            if row.rows_affected is not None:
                rows_affected_total += int(row.rows_affected)

            duration = _duration_seconds(row)
            if duration is not None:
                durations.append(duration)

        seconds = {
            "min": min(durations) if durations else None,
            "median": float(median(durations)) if durations else None,
            "p95": _percentile(durations, 0.95),
            "max": max(durations) if durations else None,
        }

        jobs.append(
            {
                "job": name,
                "runs": len(job_rows),
                "ok": ok,
                "failed": failed,
                "rows_affected_total": rows_affected_total,
                "seconds": seconds,
            }
        )

    jobs.sort(key=lambda item: (-item["failed"], item["job"]))
    return {"days": window_days, "jobs": jobs}


# Compatibility aliases for routers and contracts using the service-specific name.
get_cadence_runtime_profile = get_runtime_profile
cadence_runtime_profile = get_runtime_profile
runtime_profile = get_runtime_profile


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="scanner",
                    status="success",
                    started_at=now - timedelta(minutes=3),
                    finished_at=now - timedelta(minutes=2, seconds=50),
                    rows_affected=10,
                ),
                CadenceJobRun(
                    id=2,
                    job="scanner",
                    status="failed",
                    started_at=now - timedelta(minutes=2),
                    finished_at=now - timedelta(minutes=1, seconds=40),
                    rows_affected=2,
                ),
                CadenceJobRun(
                    id=3,
                    job="scanner",
                    status="success",
                    started_at=now - timedelta(minutes=1),
                    finished_at=now - timedelta(seconds=20),
                    rows_affected=8,
                ),
                CadenceJobRun(
                    id=4,
                    job="enricher",
                    status="success",
                    started_at=now - timedelta(minutes=4),
                    finished_at=now - timedelta(minutes=3, seconds=45),
                    rows_affected=4,
                ),
                CadenceJobRun(
                    id=5,
                    job="enricher",
                    status="success",
                    started_at=now - timedelta(minutes=30),
                    finished_at=now - timedelta(minutes=29),
                    rows_affected=6,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/cadence/runtime")
    def runtime_endpoint(
        days: int = 30,
        job: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return get_runtime_profile(db, days=days, job=job)

    client = TestClient(that_app)
    response = client.get("/api/cadence/runtime", params={"days": 30})
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    scanner = next(item for item in payload["jobs"] if item["job"] == "scanner")
    enricher = next(item for item in payload["jobs"] if item["job"] == "enricher")
    assert scanner["runs"] == 3
    assert scanner["failed"] == 1
    assert scanner["seconds"]["max"] >= scanner["seconds"]["min"]
    assert enricher["runs"] == 2
    print("PASS")