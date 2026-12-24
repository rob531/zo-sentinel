"""Data and computation layer for cadence job detail coverage."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


DURATION_BUCKETS: Tuple[Tuple[str, float, float], ...] = (
    ("0-60s", 0, 60),
    ("60-300s", 60, 300),
    ("300-900s", 300, 900),
    ("900-3600s", 900, 3600),
    ("3600s+", 3600, float("inf")),
)


def _parse_detail(value: Any) -> Optional[Mapping[str, Any]]:
    """Parse a detail value into an object, returning None for null data."""
    if value is None:
        return None

    if isinstance(value, Mapping):
        return value

    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None

    if isinstance(value, Mapping):
        return value
    return None


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None

    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, (int, float)):
        try:
            result = datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is not None:
        result = result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def _duration_seconds(started_at: Any, finished_at: Any) -> Optional[float]:
    started = _as_datetime(started_at)
    finished = _as_datetime(finished_at)
    if started is None or finished is None:
        return None
    return (finished - started).total_seconds()


def _bucket_for_duration(duration: float) -> str:
    if duration < 0:
        return "negative"
    for name, lower, upper in DURATION_BUCKETS:
        if lower <= duration < upper:
            return name
    return DURATION_BUCKETS[-1][0]


def compute_detail_coverage(db: Session) -> List[Dict[str, Any]]:
    """Compute detail coverage and duration histograms for cadence jobs."""
    runs = db.execute(
        select(CadenceJobRun).order_by(CadenceJobRun.id)
    ).scalars().all()

    grouped: Dict[str, List[CadenceJobRun]] = defaultdict(list)
    for run in runs:
        grouped[run.job].append(run)

    output: List[Dict[str, Any]] = []
    for job in sorted(grouped):
        job_runs = grouped[job]
        run_count = len(job_runs)
        detail_null = 0
        detail_empty = 0
        detail_populated = 0
        key_counts: Dict[str, int] = defaultdict(int)
        bucket_counts: Dict[str, int] = defaultdict(int)

        for run in job_runs:
            detail = _parse_detail(run.detail)
            if detail is None:
                detail_null += 1
            elif not detail:
                detail_empty += 1
            else:
                detail_populated += 1
                for key in detail:
                    key_counts[str(key)] += 1

            duration = _duration_seconds(run.started_at, run.finished_at)
            if duration is not None:
                bucket_counts[_bucket_for_duration(duration)] += 1

        detail_keys = []
        for key in sorted(key_counts):
            count = key_counts[key]
            pct = round((count / run_count) * 100, 2) if run_count else 0.0
            detail_keys.append({"key": key, "count": count, "pct": pct})

        duration_buckets = [
            {"bucket": name, "count": bucket_counts.get(name, 0)}
            for name, _, _ in DURATION_BUCKETS
        ]
        if bucket_counts.get("negative"):
            duration_buckets.insert(0, {"bucket": "negative", "count": bucket_counts["negative"]})

        output.append(
            {
                "job": job,
                "runs": run_count,
                "detail_null": detail_null,
                "detail_empty": detail_empty,
                "detail_populated": detail_populated,
                "detail_keys": detail_keys,
                "duration_buckets": duration_buckets,
            }
        )

    return output


def get_detail_coverage(db: Session) -> List[Dict[str, Any]]:
    """Return the per-job detail coverage report."""
    return compute_detail_coverage(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="success",
                    started_at=datetime(2024, 1, 1, 0, 0, 0),
                    finished_at=datetime(2024, 1, 1, 0, 0, 30),
                    rows_affected=10,
                    detail={"alpha": 1, "shared": 2},
                ),
                CadenceJobRun(
                    id=2,
                    job="alpha",
                    status="success",
                    started_at=datetime(2024, 1, 1, 1, 0, 0),
                    finished_at=datetime(2024, 1, 1, 1, 5, 0),
                    rows_affected=20,
                    detail={"alpha": 3},
                ),
                CadenceJobRun(
                    id=3,
                    job="alpha",
                    status="success",
                    started_at=datetime(2024, 1, 1, 2, 0, 0),
                    finished_at=None,
                    rows_affected=0,
                    detail=None,
                ),
                CadenceJobRun(
                    id=4,
                    job="beta",
                    status="success",
                    started_at=datetime(2024, 1, 1, 3, 0, 0),
                    finished_at=datetime(2024, 1, 1, 3, 2, 0),
                    rows_affected=5,
                    detail={"shared": 4, "beta": 5},
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/cadence/detail-coverage")
    def detail_coverage_endpoint(db: Session = Depends(get_session)):
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "jobs": compute_detail_coverage(db),
        }

    response = TestClient(test_app).get("/api/cadence/detail-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    assert sum(job["detail_null"] for job in payload["jobs"]) == 1
    keys = {
        item["key"]
        for job in payload["jobs"]
        for item in job["detail_keys"]
    }
    assert "shared" in keys
    print("PASS")