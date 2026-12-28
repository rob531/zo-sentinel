"""Logic for the listing-history observed-recency API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


class RecencyBucket(BaseModel):
    bucket: str
    server_count: int


class ChurnEntry(BaseModel):
    server_id: str
    observations: int
    distinct_sha256: int
    last_observed_at: datetime


class ListingHistoryRecencyResponse(BaseModel):
    bucket_days: int
    buckets: List[RecencyBucket]
    total_servers: int
    top_churn: List[ChurnEntry]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _recency_bucket(last_observed_at: datetime, now: datetime) -> str:
    age_days = (now - _as_utc(last_observed_at)).total_seconds() / 86400.0
    if age_days <= 1:
        return "0-1d"
    if age_days <= 7:
        return "2-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return "90d+"


def listing_history_recency(
    db: Session, bucket_days: int = 7, top_n: int = 20
) -> ListingHistoryRecencyResponse:
    """Compute observation recency and listing churn from listing history."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.listing_sha256,
            McpListingHistory.observed_at,
        )
    ).all()

    by_server: Dict[str, Dict[str, object]] = {}
    for server_id, listing_sha256, observed_at in rows:
        key = str(server_id)
        entry = by_server.setdefault(
            key,
            {
                "observations": 0,
                "sha256s": set(),
                "last_observed_at": _as_utc(observed_at),
            },
        )
        entry["observations"] = int(entry["observations"]) + 1
        entry["sha256s"].add(listing_sha256)
        if _as_utc(observed_at) > entry["last_observed_at"]:
            entry["last_observed_at"] = _as_utc(observed_at)

    now = datetime.now(timezone.utc)
    counts: Dict[str, int] = {}
    for entry in by_server.values():
        bucket = _recency_bucket(entry["last_observed_at"], now)
        counts[bucket] = counts.get(bucket, 0) + 1

    bucket_order = ("0-1d", "2-7d", "8-30d", "31-90d", "90d+")
    buckets = [
        RecencyBucket(bucket=bucket, server_count=counts[bucket])
        for bucket in bucket_order
        if bucket in counts
    ]

    churn = [
        {
            "server_id": server_id,
            "observations": int(entry["observations"]),
            "distinct_sha256": len(entry["sha256s"]),
            "last_observed_at": entry["last_observed_at"],
        }
        for server_id, entry in by_server.items()
    ]
    churn.sort(
        key=lambda item: (
            -item["distinct_sha256"],
            -item["observations"],
            item["server_id"],
        )
    )

    return ListingHistoryRecencyResponse(
        bucket_days=bucket_days,
        buckets=buckets,
        total_servers=len(by_server),
        top_churn=[ChurnEntry(**item) for item in churn[:top_n]],
    )


router = APIRouter(prefix="/api")


@router.get(
    "/registry/listing-history-recency",
    response_model=ListingHistoryRecencyResponse,
)
def get_listing_history_recency(
    bucket_days: int = Query(7, ge=1),
    top_n: int = Query(20, ge=0),
    db: Session = Depends(get_session),
) -> ListingHistoryRecencyResponse:
    return listing_history_recency(db, bucket_days=bucket_days, top_n=top_n)


if __name__ == "__main__":
    from datetime import timedelta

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
    McpListingHistory.__table__.create(test_engine)
    test_session = sessionmaker(bind=test_engine)()

    base_time = datetime.now(timezone.utc)
    test_session.add_all(
        [
            McpListingHistory(
                server_id="server-three",
                listing_sha256="sha-a",
                observed_at=base_time - timedelta(days=2),
            ),
            McpListingHistory(
                server_id="server-three",
                listing_sha256="sha-b",
                observed_at=base_time - timedelta(days=3),
            ),
            McpListingHistory(
                server_id="server-three",
                listing_sha256="sha-c",
                observed_at=base_time - timedelta(days=4),
            ),
            McpListingHistory(
                server_id="server-single",
                listing_sha256="sha-d",
                observed_at=base_time - timedelta(days=10),
            ),
        ]
    )
    test_session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: test_session

    try:
        response = TestClient(that_app).get(
            "/api/registry/listing-history-recency",
            params={"bucket_days": 7, "top_n": 20},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 2
        assert payload["top_churn"][0]["server_id"] == "server-three"
        assert payload["top_churn"][0]["distinct_sha256"] == 3
        assert len(payload["buckets"]) == 2
        assert all(
            isinstance(item["server_count"], int) for item in payload["buckets"]
        )
        assert sum(item["server_count"] for item in payload["buckets"]) == 2
        print("PASS")
    finally:
        test_session.close()
        test_engine.dispose()