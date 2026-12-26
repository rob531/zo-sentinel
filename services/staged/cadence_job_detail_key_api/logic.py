"""logic.py -- the service's data/computation layer (one concern, one file).

Imports the real application database session and ORM model. The computation
reads cadence job-run metadata and summarizes the top-level JSON keys present
in each detail object.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def get_detail_keys(db: Session, job: Optional[str] = None) -> Dict[str, Any]:
    """Return the top-level detail keys found across cadence job runs.

    ``job`` restricts the scan to matching job names when supplied. Runs with
    a NULL or non-object ``detail`` value are still scanned but contribute no
    keys.
    """
    statement = select(CadenceJobRun.job, CadenceJobRun.detail)
    if job is not None:
        statement = statement.where(CadenceJobRun.job == job)

    rows = db.execute(statement).all()

    counts: Dict[str, int] = defaultdict(int)
    jobs_by_key: Dict[str, set[str]] = defaultdict(set)

    for run_job, detail in rows:
        if not isinstance(detail, dict):
            continue

        for key in detail.keys():
            if not isinstance(key, str):
                continue
            counts[key] += 1
            if run_job is not None:
                jobs_by_key[key].add(str(run_job))

    ordered_keys = sorted(counts, key=lambda key: (-counts[key], key))[:200]
    keys = [
        {
            "key": key,
            "count": counts[key],
            "jobs": sorted(jobs_by_key.get(key, set())),
        }
        for key in ordered_keys
    ]

    return {
        "runs_scanned": len(rows),
        "distinct_keys": len(counts),
        "keys": keys,
    }


# Keep the common computation naming available to thin routers.
compute_detail_keys = get_detail_keys
detail_key_summary = get_detail_keys


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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

    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="ok",
                    detail={"rows": 3, "note": "first"},
                    started_at=datetime.now(timezone.utc),
                ),
                CadenceJobRun(
                    id=2,
                    job="beta",
                    status="ok",
                    detail={"rows": 4},
                    started_at=datetime.now(timezone.utc),
                ),
                CadenceJobRun(
                    id=3,
                    job="alpha",
                    status="ok",
                    detail=None,
                    started_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/cadence/detail-keys")
    def detail_keys_endpoint(
        job: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_detail_keys(db, job)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/cadence/detail-keys")
    assert response.status_code == 200
    payload = response.json()
    assert payload["runs_scanned"] == 3
    assert next(item for item in payload["keys"] if item["key"] == "rows")["count"] == 2
    print("PASS")