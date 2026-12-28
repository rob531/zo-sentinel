"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the service's logic module.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

# The service's business logic lives in the sibling ``logic`` module.
# It returns a list of dictionaries matching the ``JobProfile`` schema.
from .logic import get_cadence_job_run_status_profile

router = APIRouter(prefix="/api", tags=["cadence_job_run_status_profile"])


class JobProfile(BaseModel):
    job: str
    runs: int
    status_counts: Dict[str, int]
    success_rate: float
    avg_duration_seconds: Optional[float]
    rows_affected_total: int
    last_run_at: Optional[datetime]


class ProfileResponse(BaseModel):
    jobs: List[JobProfile]


@router.get(
    "/profile/cadence-job-runs",
    response_model=ProfileResponse,
    summary="Roll‑up status profile for Cadence job runs",
)
def get_profile(db: Session = Depends(get_session)) -> ProfileResponse:
    """Return per‑job roll‑up statistics for Cadence job runs."""
    raw = get_cadence_job_run_status_profile(db)
    return ProfileResponse(jobs=[JobProfile(**item) for item in raw])


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":  # pragma: no cover
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # ------------------------------------------------------------------- #
    # In‑memory SQLite setup (overrides the real DB dependency)
    # ------------------------------------------------------------------- #
    TEST_ENGINE = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSessionLocal = sessionmaker(bind=TEST_ENGINE)

    # Create tables for the models we need.
    from app.models import Base  # Base is the declarative base used by all models.

    Base.metadata.create_all(bind=TEST_ENGINE)

    # Dependency override that yields a session bound to the in‑memory engine.
    def get_test_session() -> Session:  # type: ignore[misc]
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------- #
    # Seed test data: 4 rows, 2 jobs, 3 distinct statuses
    # ------------------------------------------------------------------- #
    now = datetime.utcnow()
    seed_rows = [
        CadenceJobRun(
            id=1,
            job="job_alpha",
            status="success",
            started_at=now,
            finished_at=now,
            rows_affected=100,
            detail={},
        ),
        CadenceJobRun(
            id=2,
            job="job_alpha",
            status="failed",
            started_at=now,
            finished_at=now,
            rows_affected=50,
            detail={},
        ),
        CadenceJobRun(
            id=3,
            job="job_beta",
            status="running",
            started_at=now,
            finished_at=None,
            rows_affected=0,
            detail={},
        ),
        CadenceJobRun(
            id=4,
            job="job_beta",
            status="success",
            started_at=now,
            finished_at=now,
            rows_affected=200,
            detail={},
        ),
    ]

    with TestSessionLocal() as sess:
        sess.add_all(seed_rows)
        sess.commit()

    # ------------------------------------------------------------------- #
    # Build FastAPI app with the router and dependency override
    # ------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute request and validate contract
    # ------------------------------------------------------------------- #
    resp = client.get("/api/profile/cadence-job-runs")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()
    assert "jobs" in data, "Response missing 'jobs' key"
    jobs = data["jobs"]
    assert isinstance(jobs, list), "'jobs' is not a list"
    assert len(jobs) == 2, f"Expected 2 jobs, got {len(jobs)}"

    # Find job_alpha entry
    job_alpha = next((j for j in jobs if j["job"] == "job_alpha"), None)
    assert job_alpha is not None, "job_alpha not present in response"

    # Known status count for job_alpha: 1 success, 1 failed
    assert job_alpha["status_counts"].get("success") == 1, "Incorrect success count"
    assert job_alpha["status_counts"].get("failed") == 1, "Incorrect failed count"

    # Known rows_affected_total for job_alpha: 150
    assert job_alpha["rows_affected_total"] == 150, "Incorrect rows_affected_total"

    print("PASS")