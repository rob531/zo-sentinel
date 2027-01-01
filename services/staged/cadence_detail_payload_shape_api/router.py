"""HTTP surface for the cadence detail payload shape service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import detail_payload_shape

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class JobPayloadShape(BaseModel):
    job: str
    runs: int
    null_detail_runs: int
    top_level_keys: list[str]


class DetailPayloadShapeResponse(BaseModel):
    jobs: list[JobPayloadShape]


@router.get("/detail-payload-shape", response_model=DetailPayloadShapeResponse)
def get_detail_payload_shape(
    db: Session = Depends(get_session),
) -> DetailPayloadShapeResponse:
    result: Any = detail_payload_shape(db)
    if isinstance(result, dict):
        jobs = result.get("jobs", [])
    else:
        jobs = result
    return DetailPayloadShapeResponse(jobs=jobs)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import CadenceJobRun

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="job-one",
                    status="finished",
                    started_at=datetime.now(timezone.utc),
                    detail=None,
                ),
                CadenceJobRun(
                    job="job-one",
                    status="finished",
                    started_at=datetime.now(timezone.utc),
                    detail={"a": 1, "b": 2},
                ),
                CadenceJobRun(
                    job="job-two",
                    status="finished",
                    started_at=datetime.now(timezone.utc),
                    detail=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/cadence/detail-payload-shape")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    first_job = payload["jobs"][0]
    assert first_job["runs"] == 2
    assert first_job["null_detail_runs"] == 1
    assert "a" in first_job["top_level_keys"]
    print("PASS")