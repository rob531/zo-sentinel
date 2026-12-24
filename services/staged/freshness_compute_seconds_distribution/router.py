"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Float, JSON, MetaData, String, Table, create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import FreshnessStat

from .logic import compute_freshness_cost_profile

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceCostProfile(BaseModel):
    surface: str
    count: int
    avg_compute_seconds: float
    max_compute_seconds: float
    p50_compute_seconds: float
    p90_compute_seconds: float
    slow_surfaces_over_60s: int


class ComputeSecondsDistributionResponse(BaseModel):
    surfaces: list[SurfaceCostProfile]
    total_surfaces: int


@router.get(
    "/compute-seconds",
    response_model=ComputeSecondsDistributionResponse,
)
def get_compute_seconds_distribution(
    db: Session = Depends(get_session),
) -> ComputeSecondsDistributionResponse:
    rows = db.execute(
        select(
            FreshnessStat.surface,
            FreshnessStat.computed_at,
            FreshnessStat.compute_seconds,
        )
    ).all()

    result: dict[str, Any] = compute_freshness_cost_profile(
        [
            {
                "surface": row.surface,
                "computed_at": row.computed_at,
                "compute_seconds": row.compute_seconds,
            }
            for row in rows
        ]
    )
    return ComputeSecondsDistributionResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_metadata = MetaData()
    Table(
        "freshness_stats",
        test_metadata,
        Column("surface", String, nullable=False),
        Column("payload", JSON, nullable=False),
        Column("computed_at", DateTime, nullable=False),
        Column("compute_seconds", Float, nullable=False),
    )
    test_metadata.create_all(test_engine)

    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    seed_rows = [
        ("A", 0.5),
        ("A", 1.5),
        ("B", 120.0),
    ]
    for surface, compute_seconds in seed_rows:
        seed_session = TestSession()
        seed_session.add(
            FreshnessStat(
                surface=surface,
                payload={},
                computed_at=datetime(2024, 1, 1, 0, 0, 0),
                compute_seconds=compute_seconds,
            )
        )
        seed_session.commit()
        seed_session.close()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/freshness/compute-seconds")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["surfaces"]) == 2
        surface_b = next(
            surface for surface in payload["surfaces"] if surface["surface"] == "B"
        )
        assert surface_b["slow_surfaces_over_60s"] == 1
        assert surface_b["p90_compute_seconds"] >= 120.0

    print("PASS")