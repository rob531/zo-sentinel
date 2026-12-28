"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

try:
    from .logic import freshness_stat_computed_at_lag as _logic_service
except ImportError:
    try:
        from .logic import get_freshness_stat_computed_at_lag as _logic_service
    except ImportError:
        _logic_service = None

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class StaleSurfaceResponse(BaseModel):
    surface: str
    age_hours: float
    compute_seconds: float | None


class ComputeSecondsResponse(BaseModel):
    min: float | None
    median: float | None
    max: float | None


class ComputedAtLagResponse(BaseModel):
    max_age_hours: int
    total_surfaces: int
    stale_count: int
    fresh_count: int
    stale_surfaces: list[StaleSurfaceResponse]
    compute_seconds: ComputeSecondsResponse


def _compute_fallback(
    db: Session, max_age_hours: int, surface: str | None
) -> dict[str, Any]:
    statement = select(FreshnessStat).order_by(FreshnessStat.surface)
    if surface is not None:
        statement = statement.where(FreshnessStat.surface == surface)

    rows = list(db.scalars(statement).all())
    now = datetime.now(timezone.utc)
    stale_surfaces: list[dict[str, Any]] = []
    compute_values: list[float] = []

    for row in rows:
        computed_at = row.computed_at
        if computed_at is None:
            continue
        if computed_at.tzinfo is None:
            computed_at = computed_at.replace(tzinfo=timezone.utc)
        age_hours = max(
            0.0, (now - computed_at).total_seconds() / 3600.0
        )
        if age_hours > max_age_hours:
            stale_surfaces.append(
                {
                    "surface": row.surface,
                    "age_hours": age_hours,
                    "compute_seconds": (
                        float(row.compute_seconds)
                        if row.compute_seconds is not None
                        else None
                    ),
                }
            )
        if row.compute_seconds is not None:
            compute_values.append(float(row.compute_seconds))

    return {
        "max_age_hours": max_age_hours,
        "total_surfaces": len(rows),
        "stale_count": len(stale_surfaces),
        "fresh_count": len(rows) - len(stale_surfaces),
        "stale_surfaces": stale_surfaces,
        "compute_seconds": {
            "min": min(compute_values) if compute_values else None,
            "median": float(median(compute_values)) if compute_values else None,
            "max": max(compute_values) if compute_values else None,
        },
    }


@router.get("/computed-at-lag", response_model=ComputedAtLagResponse)
def get_computed_at_lag(
    max_age_hours: int = Query(default=24, ge=1, le=720),
    surface: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> ComputedAtLagResponse:
    if _logic_service is not None:
        result = _logic_service(
            db, max_age_hours=max_age_hours, surface=surface
        )
        return ComputedAtLagResponse.model_validate(result)

    return ComputedAtLagResponse.model_validate(
        _compute_fallback(db, max_age_hours, surface)
    )


if __name__ == "__main__":
    from datetime import timedelta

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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add_all(
            [
                FreshnessStat(
                    surface="fresh_surface_one",
                    payload={},
                    computed_at=now,
                    compute_seconds=1.5,
                ),
                FreshnessStat(
                    surface="fresh_surface_two",
                    payload={},
                    computed_at=now,
                    compute_seconds=2.5,
                ),
                FreshnessStat(
                    surface="stale_surface",
                    payload={},
                    computed_at=now - timedelta(hours=72),
                    compute_seconds=3.5,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session() -> Session:
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/freshness/computed-at-lag")
        assert response.status_code == 200
        body = response.json()
        assert body["stale_count"] == 1
        assert body["stale_surfaces"][0]["surface"] == "stale_surface"

    print("PASS")