"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import List, Optional

from app.db import get_session
from .logic import cadence_runtime_profile

router = APIRouter(prefix="/api/cadence", tags=["cadence_runtime_profile"])


class SecondsStats(BaseModel):
    min: float = Field(..., description="Minimum duration in seconds")
    median: float = Field(..., description="Median duration in seconds")
    p95: float = Field(..., description="95th percentile duration in seconds")
    max: float = Field(..., description="Maximum duration in seconds")


class JobStats(BaseModel):
    job: str = Field(..., description="Job name")
    runs: int = Field(..., description="Total runs in the window")
    ok: int = Field(..., description="Successful runs")
    failed: int = Field(..., description="Failed runs")
    rows_affected_total: int = Field(..., description="Sum of rows_affected")
    seconds: SecondsStats = Field(..., description="Duration statistics")


class RuntimeProfileResponse(BaseModel):
    days: int = Field(..., description="Number of days in the query window")
    jobs: List[JobStats] = Field(..., description="Per‑job statistics")


@router.get("/runtime", response_model=RuntimeProfileResponse)
def get_runtime(
    days: int = Query(7, ge=1, description="Number of days to look back"),
    job: Optional[str] = Query(None, description="Filter to a single job name"),
    db: Session = Depends(get_session),
) -> RuntimeProfileResponse:
    """
    Return runtime profiling information for Cadence jobs.

    Delegates the heavy lifting to `cadence_runtime_profile` in `logic.py`.
    """
    result = cadence_runtime_profile(db, days=days, job=job)
    return RuntimeProfileResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base
    from app.models import CadenceJobRun

    # ------------------------------------------------------------------- #
    # In‑memory SQLite setup
    # ------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    Base.metadata.create_all(bind=engine)

    # ------------------------------------------------------------------- #
    # Seed test data (timestamps relative to now so the window always includes them)
    # ------------------------------------------------------------------- #
    now = datetime.datetime.utcnow()
    test_runs = [
        CadenceJobRun(
            job="scanner",
            status="failed",
            started_at=now - datetime.timedelta(hours=2, minutes=0),
            finished_at=now - datetime.timedelta(hours=1, minutes=30),
            rows_affected=10,
            detail="",
        ),
        CadenceJobRun(
            job="scanner",
            status="success",
            started_at=now - datetime.timedelta(hours=1, minutes=20),
            finished_at=now - datetime.timedelta(hours=1, minutes=10),
            rows_affected=5,
            detail="",
        ),
        CadenceJobRun(
            job="scanner",
            status="success",
            started_at=now - datetime.timedelta(hours=1, minutes=0),
            finished_at=now - datetime.timedelta(minutes=50),
            rows_affected=8,
            detail="",
        ),
        CadenceJobRun(
            job="enricher",
            status="success",
            started_at=now - datetime.timedelta(hours=3, minutes=0),
            finished_at=now - datetime.timedelta(hours=2, minutes=45),
            rows_affected=12,
            detail="",
        ),
        CadenceJobRun(
            job="enricher",
            status="success",
            started_at=now - datetime.timedelta(hours=2, minutes=30),
            finished_at=now - datetime.timedelta(hours=2, minutes=15),
            rows_affected=7,
            detail="",
        ),
    ]

    with TestingSessionLocal() as sess:
        sess.add_all(test_runs)
        sess.commit()

    # ------------------------------------------------------------------- #
    # Dependency override for the test FastAPI app
    # ------------------------------------------------------------------- #
    def get_test_session():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # ------------------------------------------------------------------- #
    # Execute test request and validate contract
    # ------------------------------------------------------------------- #
    response = client.get("/api/cadence/runtime?days=1")
    assert response.status_code == 200, f"Unexpected status: {response.status_code}"
    payload = response.json()

    assert payload["days"] == 1
    jobs = payload["jobs"]
    assert len(jobs) == 2, f"Expected 2 job entries, got {len(jobs)}"

    scanner = next(j for j in jobs if j["job"] == "scanner")
    assert scanner["runs"] == 3, f"Scanner runs {scanner['runs']}"
    assert scanner["failed"] == 1, f"Scanner failed {scanner['failed']}"
    assert scanner["seconds"]["max"] >= scanner["seconds"]["min"], "max < min for scanner"

    enricher = next(j for j in jobs if j["job"] == "enricher")
    assert enricher["runs"] == 2, f"Enricher runs {enricher['runs']}"

    print("PASS")