"""Data and computation layer for listing SHA-256 duplication rates."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def compute_duplicate_rate(db: Session, days: int) -> Dict[str, object]:
    """Compute per-source duplicate listing SHA-256 statistics."""
    if days < 0:
        raise ValueError("days must be non-negative")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    listing_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            func.count(McpListingHistory.id),
            func.count(func.distinct(McpListingHistory.listing_sha256)),
        )
        .where(McpListingHistory.observed_at >= cutoff)
        .group_by(McpListingHistory.registry_source)
    ).all()

    duplicate_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            func.count(func.distinct(McpListingHistory.listing_sha256)),
        )
        .where(
            McpListingHistory.observed_at >= cutoff,
            McpListingHistory.listing_sha256.is_not(None),
        )
        .group_by(McpListingHistory.registry_source)
        .having(func.count(func.distinct(McpListingHistory.server_id)) > 1)
    ).all()

    duplicated_by_source: Dict[str, int] = {}
    for source, duplicated_sha256 in duplicate_rows:
        duplicated_by_source[source or "unknown"] = int(duplicated_sha256)

    by_source: List[Dict[str, object]] = []
    for source, listings, distinct_sha256 in listing_rows:
        source_name = source or "unknown"
        duplicated_sha256 = duplicated_by_source.get(source_name, 0)
        distinct_count = int(distinct_sha256)
        duplicate_rate = (
            float(duplicated_sha256) / distinct_count if distinct_count else 0.0
        )
        by_source.append(
            {
                "registry_source": source_name,
                "listings": int(listings),
                "distinct_sha256": distinct_count,
                "duplicated_sha256": duplicated_sha256,
                "duplicate_rate": duplicate_rate,
            }
        )

    by_source.sort(key=lambda row: str(row["registry_source"]))
    return {"days": days, "by_source": by_source}


compute_listing_sha256_duplicate_rate = compute_duplicate_rate
listing_sha256_duplicate_rate = compute_duplicate_rate
duplicate_rate_by_source = compute_duplicate_rate
get_duplicate_rate = compute_duplicate_rate


def _self_test() -> None:
    from fastapi import Depends, FastAPI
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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/listing-sha256-duplication")
    def duplicate_rate_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return compute_duplicate_rate(db, days)

    observed_at = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-alpha",
                    listing_sha256="a" * 64,
                    name="Alpha",
                    registry_source="alpha",
                    observed_at=observed_at,
                ),
                McpListingHistory(
                    server_id="server-alpha-alias",
                    listing_sha256="a" * 64,
                    name="Alpha alias",
                    registry_source="alpha",
                    observed_at=observed_at,
                ),
                McpListingHistory(
                    server_id="server-beta",
                    listing_sha256="b" * 64,
                    name="Beta",
                    registry_source="beta",
                    observed_at=observed_at,
                ),
            ]
        )
        session.commit()

    with TestClient(local_app) as client:
        response = client.get(
            "/api/registry/listing-sha256-duplication", params={"days": 30}
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 30
        sources = {
            row["registry_source"]: row for row in payload["by_source"]
        }
        assert sources["alpha"]["duplicate_rate"] == 1.0
        assert sources["alpha"]["distinct_sha256"] == 1
        assert sources["alpha"]["duplicated_sha256"] == 1
        assert sources["beta"]["duplicate_rate"] == 0.0
        assert sources["beta"]["distinct_sha256"] == 1
        assert sources["beta"]["duplicated_sha256"] == 0

    print("PASS")


if __name__ == "__main__":
    _self_test()