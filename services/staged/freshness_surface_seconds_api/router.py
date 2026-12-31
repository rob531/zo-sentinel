from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import FreshnessStat

try:
    from .logic import list_freshness_surfaces as _logic_list_freshness_surfaces
except ImportError:
    _logic_list_freshness_surfaces = None


router = APIRouter(prefix="/api", tags=["freshness"])


class FreshnessSurface(BaseModel):
    surface: str
    rows: int
    latest_computed_at: Optional[datetime]
    latest_compute_seconds: Optional[float]
    mean_compute_seconds: float
    stale: bool


class FreshnessSurfaceList(BaseModel):
    count: int
    surfaces: List[FreshnessSurface]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _collect_freshness_surfaces(session: Session) -> List[FreshnessSurface]:
    records = (
        session.query(FreshnessStat)
        .order_by(FreshnessStat.computed_at.desc())
        .all()
    )

    grouped: Dict[str, List[FreshnessStat]] = {}
    for record in records:
        grouped.setdefault(str(record.surface), []).append(record)

    now = datetime.now(timezone.utc)
    result: List[FreshnessSurface] = []

    for surface, surface_records in grouped.items():
        latest = surface_records[0]
        latest_computed_at = latest.computed_at
        latest_compute_seconds = (
            float(latest.compute_seconds)
            if latest.compute_seconds is not None
            else None
        )

        compute_values = [
            float(record.compute_seconds)
            for record in surface_records
            if record.compute_seconds is not None
        ]
        mean_compute_seconds = (
            sum(compute_values) / len(compute_values)
            if compute_values
            else 0.0
        )

        stale = False
        if latest_computed_at is not None:
            stale = (now - _as_utc(latest_computed_at)).total_seconds() > 3600
        if latest_compute_seconds is not None and latest_compute_seconds > 30:
            stale = True

        result.append(
            FreshnessSurface(
                surface=surface,
                rows=len(surface_records),
                latest_computed_at=latest_computed_at,
                latest_compute_seconds=latest_compute_seconds,
                mean_compute_seconds=mean_compute_seconds,
                stale=stale,
            )
        )

    return result


@router.get(
    "/freshness/surfaces",
    response_model=FreshnessSurfaceList,
    summary="List freshness surfaces and their staleness",
)
def list_freshness_surfaces(
    session: Session = Depends(get_session),
) -> FreshnessSurfaceList:
    surfaces = _collect_freshness_surfaces(session)
    return FreshnessSurfaceList(count=len(surfaces), surfaces=surfaces)


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FreshnessStat.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    now = datetime.now(timezone.utc)
    with TestingSession() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="fresh",
                    payload={},
                    computed_at=now,
                    compute_seconds=1.0,
                ),
                FreshnessStat(
                    surface="stale",
                    payload={},
                    computed_at=now - timedelta(seconds=7200),
                    compute_seconds=99.5,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(test_app) as client:
        response = client.get("/api/freshness/surfaces")
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 2

        surfaces = {item["surface"]: item for item in body["surfaces"]}
        assert surfaces["stale"]["stale"] is True
        assert surfaces["fresh"]["stale"] is False
        assert surfaces["fresh"]["mean_compute_seconds"] >= 0
        assert surfaces["stale"]["mean_compute_seconds"] >= 0

    print("PASS")


if __name__ == "__main__":
    _run_self_test()