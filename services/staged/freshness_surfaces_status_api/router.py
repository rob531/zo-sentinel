"""HTTP surface for freshness statistics."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import get_freshness_surfaces

router = APIRouter(prefix="/api", tags=["freshness"])


class SurfaceStatus(BaseModel):
    surface: str
    computed_at: str
    compute_seconds: float
    age_seconds: int
    status: Literal["fresh", "stale"]


class FreshnessSurfacesResponse(BaseModel):
    surfaces: list[SurfaceStatus]
    stale_count: int
    total: int


def _computed_at_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


@router.get("/freshness/surfaces", response_model=FreshnessSurfacesResponse)
def get_surfaces(db: Session = Depends(get_session)) -> FreshnessSurfacesResponse:
    rows = get_freshness_surfaces(db)
    surfaces: list[SurfaceStatus] = []

    for row in rows:
        age_seconds = max(0, int(row.get("age_seconds") or 0))
        compute_seconds = float(row.get("compute_seconds") or 0.0)
        surface = str(row.get("surface") or "")
        surfaces.append(
            SurfaceStatus(
                surface=surface,
                computed_at=_computed_at_string(row.get("computed_at")),
                compute_seconds=compute_seconds,
                age_seconds=age_seconds,
                status="stale" if age_seconds > 900 else "fresh",
            )
        )

    surfaces.sort(key=lambda item: item.surface)
    return FreshnessSurfacesResponse(
        surfaces=surfaces,
        stale_count=sum(item.status == "stale" for item in surfaces),
        total=len(surfaces),
    )


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def test_session():
        with TestSession() as session:
            yield session

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="alpha",
                    payload={"state": "ok"},
                    computed_at=now - timedelta(seconds=10),
                    compute_seconds=1.25,
                ),
                FreshnessStat(
                    surface="beta",
                    payload={"state": "ok"},
                    computed_at=now - timedelta(seconds=20),
                    compute_seconds=2.5,
                ),
                FreshnessStat(
                    surface="gamma",
                    payload={"state": "ok"},
                    computed_at=now - timedelta(seconds=1000),
                    compute_seconds=3.75,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = test_session

    response = TestClient(test_app).get("/api/freshness/surfaces")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["stale_count"] == 1
    assert [item["surface"] for item in body["surfaces"]] == ["alpha", "beta", "gamma"]
    print("PASS")