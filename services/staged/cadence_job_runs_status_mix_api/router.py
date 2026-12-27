"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import status_mix

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class JobStatusMix(BaseModel):
    job: str
    total_runs: int
    ok_runs: int
    failed_runs: int
    last_status: str
    last_started_at: datetime | None = None
    total_rows_affected: int


class StatusMixResponse(BaseModel):
    generated_at: datetime
    jobs: list[JobStatusMix]


@router.get("/status-mix", response_model=StatusMixResponse)
def get_status_mix(db: Session = Depends(get_session)) -> StatusMixResponse:
    payload = status_mix(db)
    if isinstance(payload, dict):
        return StatusMixResponse(
            generated_at=payload.get("generated_at", datetime.now(timezone.utc)),
            jobs=payload.get("jobs", []),
        )
    return StatusMixResponse(
        generated_at=datetime.now(timezone.utc),
        jobs=payload,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import CadenceJobRun

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)

    with testing_session() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 12, 0, 0),
                    finished_at=datetime(2025, 1, 1, 12, 1, 0),
                    rows_affected=10,
                ),
                CadenceJobRun(
                    id=2,
                    job="beta",
                    status="failed",
                    started_at=datetime(2025, 1, 1, 13, 0, 0),
                    finished_at=datetime(2025, 1, 1, 13, 1, 0),
                    rows_affected=0,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with testing_session() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/cadence/status-mix")
    assert response.status_code == 200
    body = response.json()
    assert len(body["jobs"]) == 2
    failed_job = next(job for job in body["jobs"] if job["job"] == "beta")
    assert failed_job["failed_runs"] == 1
    print("PASS")