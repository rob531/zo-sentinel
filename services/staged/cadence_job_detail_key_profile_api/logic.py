"""Logic for cadence job detail-key profiling."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


def _top_level_keys(detail: Any) -> List[str]:
    """Return the top-level keys from a JSON object detail."""
    value = detail
    if isinstance(value, (str, bytes, bytearray)):
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
            return []
    if isinstance(value, dict):
        return [str(key) for key in value]
    return []


def detail_key_profile(db: Session) -> Dict[str, Any]:
    """Build a per-job frequency profile of detail JSON keys."""
    records = db.execute(
        select(CadenceJobRun.job, CadenceJobRun.detail)
    ).all()

    rows_by_job: Dict[str, int] = defaultdict(int)
    counts_by_job: Dict[str, Counter[str]] = defaultdict(Counter)

    for job, detail in records:
        job_name = str(job)
        rows_by_job[job_name] += 1
        counts_by_job[job_name].update(_top_level_keys(detail))

    jobs = []
    for job_name in sorted(rows_by_job):
        counts = counts_by_job[job_name]
        jobs.append(
            {
                "job": job_name,
                "rows": rows_by_job[job_name],
                "keys": [
                    {"key": key, "count": count}
                    for key, count in sorted(
                        counts.items(), key=lambda item: (-item[1], item[0])
                    )
                ],
            }
        )

    return {"jobs": jobs, "total_rows": len(records)}


def get_detail_key_profile(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the detail-key profile computation."""
    return detail_key_profile(db)


def compute_detail_key_profile(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the detail-key profile computation."""
    return detail_key_profile(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    CadenceJobRun.__table__.create(test_engine)

    started_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with TestSession() as test_db:
        test_db.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="success",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=1,
                    detail={"shared": {"value": 1}},
                ),
                CadenceJobRun(
                    id=2,
                    job="alpha",
                    status="success",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=2,
                    detail={"shared": {"value": 2}},
                ),
                CadenceJobRun(
                    id=3,
                    job="beta",
                    status="success",
                    started_at=started_at,
                    finished_at=started_at,
                    rows_affected=3,
                    detail={"shared": {"value": 3}},
                ),
            ]
        )
        test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/cadence/detail-keys")
    def read_detail_keys(db: Session = Depends(get_session)):
        return detail_key_profile(db)

    def override_get_session():
        with TestSession() as test_db:
            yield test_db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/cadence/detail-keys")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert len(payload["jobs"]) == 2
    assert [job["job"] for job in payload["jobs"]] == ["alpha", "beta"]
    for job in payload["jobs"]:
        assert sum(key["count"] for key in job["keys"]) == job["rows"]

    print("PASS")