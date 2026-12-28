"""HTTP surface for listing observation recency."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Iterator

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory

from .logic import observed_recency

router = APIRouter(prefix="/api", tags=["listing"])


class LaneCount(BaseModel):
    lane: str
    count: int


class ObservedRecencyBucket(BaseModel):
    window: str
    count: int
    servers: int
    lanes: list[LaneCount]


class ObservedRecencyResponse(BaseModel):
    days: int
    total: int
    buckets: list[ObservedRecencyBucket]


@router.get(
    "/listing/observed-recency",
    response_model=ObservedRecencyResponse,
)
def get_observed_recency(
    days: int = Query(default=30, ge=0),
    db: Session = Depends(get_session),
) -> ObservedRecencyResponse:
    return ObservedRecencyResponse(**observed_recency(db, days))


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    with testing_session() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-0d",
                    listing_sha256="sha-0d",
                    name="zero-day",
                    lane="primary",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-2d",
                    listing_sha256="sha-2d",
                    name="two-day",
                    lane="secondary",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    server_id="server-20d",
                    listing_sha256="sha-20d",
                    name="twenty-day",
                    lane="primary",
                    observed_at=now - timedelta(days=20),
                ),
                McpListingHistory(
                    server_id="server-200d",
                    listing_sha256="sha-200d",
                    name="two-hundred-day",
                    lane="secondary",
                    observed_at=now - timedelta(days=200),
                ),
            ]
        )
        session.commit()

    def override_get_session() -> Iterator[Session]:
        with testing_session() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/listing/observed-recency")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["buckets"]) == 5
        assert payload["buckets"][0]["count"] == 1
        assert payload["buckets"][-1]["count"] == 1

    print("PASS")