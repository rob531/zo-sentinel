"""router.py -- read-only duplicate listing API.

Exposes `router` for the service HTTP surface. The endpoint reads listing
history through the real application session and delegates aggregation to
logic.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import compute_listing_duplicate_clusters

router = APIRouter(prefix="/api", tags=["registry"])


class DuplicateServer(BaseModel):
    server_id: str
    name: str | None = None
    registry_source: str | None = None
    first_observed: str | None = None
    last_observed: str | None = None


class DuplicateCluster(BaseModel):
    listing_sha256: str
    server_count: int
    servers: list[DuplicateServer]


class ListingDuplicatesResponse(BaseModel):
    days: int
    generated_at: str
    duplicate_cluster_count: int
    duplicate_server_count: int
    clusters: list[DuplicateCluster]


def _is_within_window(observed_at, cutoff: datetime) -> bool:
    if observed_at is None:
        return True
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    return observed_at >= cutoff


@router.get(
    "/registry/listing-duplicates",
    response_model=ListingDuplicatesResponse,
)
def get_listing_duplicates(
    days: int = Query(30, ge=0),
    limit: int = Query(50, ge=0),
    db: Session = Depends(get_session),
) -> ListingDuplicatesResponse:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    result = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.listing_sha256,
            McpListingHistory.name,
            McpListingHistory.registry_source,
            McpListingHistory.observed_at,
        )
    )

    rows = [
        tuple(row)
        for row in result.all()
        if _is_within_window(row.observed_at, cutoff)
    ]
    computed = compute_listing_duplicate_clusters(rows)

    clusters = list(computed.get("clusters", []))
    clusters.sort(key=lambda cluster: cluster.get("server_count", 0), reverse=True)
    if limit < len(clusters):
        clusters = clusters[:limit]

    return ListingDuplicatesResponse(
        days=days,
        generated_at=computed.get("generated_at")
        or datetime.now(timezone.utc).isoformat(),
        duplicate_cluster_count=computed.get("duplicate_cluster_count", len(clusters)),
        duplicate_server_count=computed.get(
            "duplicate_server_count",
            sum(cluster.get("server_count", 0) for cluster in clusters),
        ),
        clusters=clusters,
    )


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
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="deadbeef",
                    name="Listing A",
                    registry_source="source-a",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    listing_sha256="deadbeef",
                    name="Listing B",
                    registry_source="source-b",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    listing_sha256="uniquehash",
                    name="Listing C",
                    registry_source="source-c",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield session

        test_app.dependency_overrides[get_session] = override_get_session
        client = TestClient(test_app)
        response = client.get("/api/registry/listing-duplicates")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["duplicate_cluster_count"] == 1, payload
        cluster = payload["clusters"][0]
        assert cluster["server_count"] == 2, payload
        assert {server["server_id"] for server in cluster["servers"]} == {
            "server-a",
            "server-b",
        }, payload

    print("PASS")