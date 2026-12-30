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

from fastapi import APIRouter, Depends, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory

from .logic import advisory_published_trend

router = APIRouter(prefix="/api", tags=["advisory"])


class SeverityCounts(BaseModel):
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    unknown: int = 0


class TrendPoint(BaseModel):
    month: str
    total: int
    by_severity: dict[str, int]


class PublishedTrendResponse(BaseModel):
    months: int
    series: list[TrendPoint]


@router.get(
    "/advisories/published-trend",
    response_model=PublishedTrendResponse,
)
def get_published_trend(
    months: int = Query(12, ge=1),
    db: Session = Depends(get_session),
) -> PublishedTrendResponse:
    result: Any = advisory_published_trend(db, months=months)

    if isinstance(result, tuple):
        result_months, series = result
    else:
        result_months = result["months"]
        series = result["series"]

    return PublishedTrendResponse(
        months=int(result_months),
        series=[TrendPoint(**point) for point in series],
    )


if __name__ == "__main__":
    from fastapi import FastAPI

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestingSession() as session:
            yield session

    now = datetime.now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def month_at_offset(offset: int) -> datetime:
        month_index = month_start.month - 1 + offset
        year = month_start.year + month_index // 12
        month = month_index % 12 + 1
        return month_start.replace(year=year, month=month)

    with TestingSession() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="test-feed",
                    summary="critical advisory one",
                    severity="critical",
                    ecosystem="python",
                    package="example-one",
                    source_url="https://example.invalid/1",
                    published_at=month_at_offset(0).replace(day=5),
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=2,
                    feed="test-feed",
                    summary="critical advisory two",
                    severity="critical",
                    ecosystem="python",
                    package="example-two",
                    source_url="https://example.invalid/2",
                    published_at=month_at_offset(0).replace(day=6),
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=3,
                    feed="test-feed",
                    summary="high advisory",
                    severity="high",
                    ecosystem="npm",
                    package="example-three",
                    source_url="https://example.invalid/3",
                    published_at=month_at_offset(-1).replace(day=7),
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=4,
                    feed="test-feed",
                    summary="low advisory",
                    severity="low",
                    ecosystem="npm",
                    package="example-four",
                    source_url="https://example.invalid/4",
                    published_at=month_at_offset(-2).replace(day=8),
                    fetched_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/advisories/published-trend?months=12")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["series"]) == 3
        assert sum(point["total"] for point in payload["series"]) == 4
        assert any(
            point["by_severity"]["critical"] == 2
            for point in payload["series"]
        )

    print("PASS")