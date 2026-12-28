"""Listing SHA-256 duplicate detection over the real listing history table."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def get_listing_sha_duplicates(db: Session) -> Dict[str, Any]:
    """Return groups of distinct servers sharing the same listing SHA-256."""
    summary_rows = db.execute(
        select(
            McpListingHistory.listing_sha256.label("listing_sha256"),
            func.count(func.distinct(McpListingHistory.server_id)).label("occurrences"),
            func.min(McpListingHistory.observed_at).label("first_seen"),
            func.max(McpListingHistory.observed_at).label("last_seen"),
        )
        .where(McpListingHistory.listing_sha256.is_not(None))
        .group_by(McpListingHistory.listing_sha256)
        .having(func.count(func.distinct(McpListingHistory.server_id)) > 1)
        .order_by(
            func.count(func.distinct(McpListingHistory.server_id)).desc(),
            McpListingHistory.listing_sha256.asc(),
        )
    ).all()

    if not summary_rows:
        return {"groups": [], "total_groups": 0}

    listing_hashes = [row.listing_sha256 for row in summary_rows]
    server_rows = db.execute(
        select(McpListingHistory.listing_sha256, McpListingHistory.server_id)
        .where(McpListingHistory.listing_sha256.in_(listing_hashes))
        .order_by(
            McpListingHistory.listing_sha256.asc(),
            McpListingHistory.server_id.asc(),
        )
    ).all()

    servers_by_hash: Dict[str, List[str]] = {}
    for listing_sha256, server_id in server_rows:
        servers = servers_by_hash.setdefault(listing_sha256, [])
        if server_id not in servers:
            servers.append(server_id)

    groups = [
        {
            "listing_sha256": row.listing_sha256,
            "server_ids": sorted(servers_by_hash.get(row.listing_sha256, [])),
            "occurrences": int(row.occurrences),
            "first_seen": row.first_seen,
            "last_seen": row.last_seen,
        }
        for row in summary_rows
    ]
    return {"groups": groups, "total_groups": len(groups)}


listing_sha_duplicates = get_listing_sha_duplicates
get_duplicate_listing_shas = get_listing_sha_duplicates


if __name__ == "__main__":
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
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    listing_sha256="aaa",
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    registry_source="registry-a",
                    name="server-a",
                    server_id="server-a",
                ),
                McpListingHistory(
                    id=2,
                    listing_sha256="aaa",
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    registry_source="registry-b",
                    name="server-b",
                    server_id="server-b",
                ),
                McpListingHistory(
                    id=3,
                    listing_sha256="bbb",
                    observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    registry_source="registry-c",
                    name="server-c",
                    server_id="server-c",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/listing-sha-duplicates")
    def listing_sha_duplicate_route(db: Session = Depends(get_session)):
        return get_listing_sha_duplicates(db)

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/registry/listing-sha-duplicates")
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["groups"]) == 1
    assert len(payload["groups"][0]["server_ids"]) == 2
    assert payload["total_groups"] == 1
    print("PASS")