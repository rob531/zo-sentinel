"""HTTP surface for cadence job detail key profiling."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import cadence_detail_key_profile

router = APIRouter(prefix="/api", tags=["cadence-job-detail-key-profile"])


class DetailKeyCount(BaseModel):
    key: str
    count: int
    fraction: float


class CadenceDetailKeyProfileResponse(BaseModel):
    total_runs: int
    distinct_keys: int
    keys: list[DetailKeyCount]
    non_object_detail: int
    jobs: int


@router.get(
    "/profile/cadence-detail-keys",
    response_model=CadenceDetailKeyProfileResponse,
)
def get_cadence_detail_key_profile(
    db: Session = Depends(get_session),
) -> Any:
    return cadence_detail_key_profile(db)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    started_at = datetime.now(timezone.utc)
    db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="job-a",
                status="completed",
                started_at=started_at,
                finished_at=started_at,
                rows_affected=2,
                detail={"rows": 2, "alpha": 1},
            ),
            CadenceJobRun(
                id=2,
                job="job-b",
                status="completed",
                started_at=started_at,
                finished_at=started_at,
                rows_affected=3,
                detail={"rows": 3, "beta": 1},
            ),
            CadenceJobRun(
                id=3,
                job="job-c",
                status="completed",
                started_at=started_at,
                finished_at=started_at,
                rows_affected=0,
                detail=None,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    with TestClient(that_app) as client:
        response = client.get("/api/profile/cadence-detail-keys")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_runs"] == 3
        assert next(item for item in payload["keys"] if item["key"] == "rows")[
            "count"
        ] == 2
        assert payload["non_object_detail"] == 1

    db.close()
    engine.dispose()
    print("PASS")