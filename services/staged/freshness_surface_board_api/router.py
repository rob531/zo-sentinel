"""HTTP surface for the freshness statistics board."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import FreshnessStat as LogicFreshnessStat

router = APIRouter(prefix="/api", tags=["freshness"])


class SurfaceFreshness(BaseModel):
    surface: str
    computed_at: str
    compute_seconds: float
    payload: dict[str, Any]


class FreshnessSurfaceBoardResponse(BaseModel):
    surfaces: list[SurfaceFreshness]
    count: int
    generated_at: str


def _isoformat(value: datetime | str) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


@router.get(
    "/freshness/surfaces",
    response_model=FreshnessSurfaceBoardResponse,
)
def get_freshness_surfaces(
    db: Session = Depends(get_session),
) -> FreshnessSurfaceBoardResponse:
    rows = db.execute(
        select(LogicFreshnessStat).order_by(LogicFreshnessStat.surface.asc())
    ).scalars()

    surfaces = [
        SurfaceFreshness(
            surface=row.surface,
            computed_at=_isoformat(row.computed_at),
            compute_seconds=float(row.compute_seconds or 0.0),
            payload=dict(row.payload or {}),
        )
        for row in rows
    ]

    return FreshnessSurfaceBoardResponse(
        surfaces=surfaces,
        count=len(surfaces),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


def _self_test() -> None:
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    payload_column = FreshnessStat.__table__.c.payload
    original_nullable = payload_column.nullable
    payload_column.nullable = True
    try:
        FreshnessStat.__table__.create(engine)
    finally:
        payload_column.nullable = original_nullable

    with TestingSession() as session:
        session.add_all(
            [
                FreshnessStat(
                    surface="zeta",
                    payload={"state": "ready"},
                    compute_seconds=1.25,
                ),
                FreshnessStat(
                    surface="alpha",
                    payload={"state": "ready"},
                    compute_seconds=0.5,
                ),
                FreshnessStat(
                    surface="beta",
                    payload=None,
                    compute_seconds=0.75,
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

    with TestClient(test_app) as client:
        response = client.get("/api/freshness/surfaces")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert body["surfaces"][0]["surface"] == "alpha"
    assert body["surfaces"][1]["surface"] == "beta"
    assert body["surfaces"][1]["payload"] == {}
    print("PASS")


if __name__ == "__main__":
    _self_test()