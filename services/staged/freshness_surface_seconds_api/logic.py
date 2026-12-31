"""Freshness surface statistics endpoint and computation layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat


class FreshnessSurface(BaseModel):
    surface: str
    rows: int
    latest_computed_at: Optional[datetime]
    latest_compute_seconds: Optional[float]
    mean_compute_seconds: float
    stale: bool


class FreshnessSurfacesResponse(BaseModel):
    count: int
    surfaces: List[FreshnessSurface]


router = APIRouter(prefix="/api")


def _utc_datetime(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def freshness_surfaces(db: Session) -> List[FreshnessSurface]:
    """Summarize every surface recorded in the real freshness_stats table."""
    records = db.execute(
        select(FreshnessStat).order_by(FreshnessStat.computed_at.desc())
    ).scalars().all()

    grouped: Dict[str, List[FreshnessStat]] = {}
    for record in records:
        grouped.setdefault(str(record.surface), []).append(record)

    now = datetime.now(timezone.utc)
    surfaces: List[FreshnessSurface] = []
    for surface, surface_records in grouped.items():
        latest_record = surface_records[0]
        latest_computed_at = latest_record.computed_at
        latest_compute_seconds = (
            float(latest_record.compute_seconds)
            if latest_record.compute_seconds is not None
            else None
        )
        compute_values = [
            float(record.compute_seconds)
            for record in surface_records
            if record.compute_seconds is not None
        ]
        mean_compute_seconds = (
            sum(compute_values) / len(compute_values) if compute_values else 0.0
        )

        normalized_latest = _utc_datetime(latest_computed_at)
        stale = False
        if normalized_latest is not None:
            stale = (now - normalized_latest).total_seconds() > 3600
        if latest_compute_seconds is not None and latest_compute_seconds > 30:
            stale = True

        surfaces.append(
            FreshnessSurface(
                surface=surface,
                rows=len(surface_records),
                latest_computed_at=latest_computed_at,
                latest_compute_seconds=latest_compute_seconds,
                mean_compute_seconds=mean_compute_seconds,
                stale=stale,
            )
        )

    def sort_key(surface: FreshnessSurface) -> float:
        value = _utc_datetime(surface.latest_computed_at)
        return value.timestamp() if value is not None else float("-inf")

    surfaces.sort(key=sort_key, reverse=True)
    return surfaces


@router.get("/freshness/surfaces", response_model=FreshnessSurfacesResponse)
def get_freshness_surfaces(
    db: Session = Depends(get_session),
) -> FreshnessSurfacesResponse:
    surfaces = freshness_surfaces(db)
    return FreshnessSurfacesResponse(count=len(surfaces), surfaces=surfaces)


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
    FreshnessStat.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = testing_session()
        try:
            yield session
        finally:
            session.close()

    with testing_session() as session:
        session.add(
            FreshnessStat(
                surface="fresh",
                payload={"kind": "test"},
                computed_at=datetime.now(timezone.utc),
                compute_seconds=2.5,
            )
        )
        session.add(
            FreshnessStat(
                surface="stalled",
                payload={"kind": "test"},
                computed_at=datetime.now(timezone.utc).replace(year=2000),
                compute_seconds=99.5,
            )
        )
        session.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    response = TestClient(that_app).get("/api/freshness/surfaces")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    surfaces = {item["surface"]: item for item in body["surfaces"]}
    assert surfaces["stalled"]["stale"] is True
    assert surfaces["fresh"]["stale"] is False
    assert all(item["mean_compute_seconds"] >= 0 for item in body["surfaces"])
    print("PASS")