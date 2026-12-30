"""HTTP surface for freshness surface-ageing statistics."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import surface_ageing

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceAgeingEntry(BaseModel):
    surface: str
    last_computed_at: datetime
    age_seconds: float
    compute_seconds: float | None
    payload_size: int
    stale: bool


class SurfaceAgeingResponse(BaseModel):
    surfaces: list[SurfaceAgeingEntry]


@router.get("/surface-ageing", response_model=SurfaceAgeingResponse)
def get_surface_ageing(db: Session = Depends(get_session)) -> SurfaceAgeingResponse:
    result: Any = surface_ageing(db)
    surfaces = result.get("surfaces", []) if isinstance(result, dict) else result
    return SurfaceAgeingResponse(surfaces=surfaces)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                FreshnessStat(
                    surface="surface-alpha",
                    payload=[{"id": 1}, {"id": 2}],
                    compute_seconds=0.25,
                ),
                FreshnessStat(
                    surface="surface-beta",
                    payload={"first": 1, "second": 2},
                    compute_seconds=0.5,
                ),
                FreshnessStat(
                    surface="surface-gamma",
                    payload=[],
                    compute_seconds=0.1,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/freshness/surface-ageing")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["surfaces"]) == 3, body
    surfaces = {entry["surface"]: entry for entry in body["surfaces"]}
    assert surfaces["surface-alpha"]["payload_size"] == 2, body
    print("PASS")