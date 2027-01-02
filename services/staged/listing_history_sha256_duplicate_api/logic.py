"""logic.py -- the service's data/computation layer (one concern, one file).

Computes duplicate listing content from the real listing-history data. The
router remains responsible for the HTTP response model.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _as_iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def duplicate_report(db: Session) -> Dict[str, Any]:
    """Return listing hashes observed under more than one server identity."""
    rows = db.execute(
        select(
            McpListingHistory.listing_sha256,
            McpListingHistory.server_id,
            McpListingHistory.observed_at,
        )
    ).all()

    grouped: Dict[str, List[Any]] = {}
    for listing_sha256, server_id, observed_at in rows:
        if listing_sha256 is None:
            continue
        grouped.setdefault(str(listing_sha256), []).append((server_id, observed_at))

    duplicates: List[Dict[str, Any]] = []
    for listing_sha256, observations in grouped.items():
        server_ids = sorted({str(server_id) for server_id, _ in observations})
        if len(server_ids) < 2:
            continue

        observed_values = [observed_at for _, observed_at in observations if observed_at is not None]
        first_seen = _as_iso(min(observed_values)) if observed_values else None
        last_seen = _as_iso(max(observed_values)) if observed_values else None

        duplicates.append(
            {
                "listing_sha256": listing_sha256,
                "server_ids": server_ids,
                "observation_count": len(observations),
                "first_seen": first_seen,
                "last_seen": last_seen,
            }
        )

    duplicates.sort(key=lambda row: row["listing_sha256"])
    return {
        "duplicates": duplicates,
        "total_rows": len(rows),
        "duplicate_count": len(duplicates),
    }


# Descriptive aliases retained for callers that use the service terminology.
listing_sha256_duplicates = duplicate_report
duplicate_listing_hashes = duplicate_report
duplicate_rows = duplicate_report
find_duplicates = duplicate_report


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    SessionLocal = sessionmaker(bind=test_engine, expire_on_commit=False)

    with SessionLocal() as test_session:
        test_session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="sha-duplicate",
                    name="Example",
                    observed_at=datetime(2025, 1, 1, 12, 0, 0),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    listing_sha256="sha-duplicate",
                    name="Example",
                    observed_at=datetime(2025, 1, 2, 12, 0, 0),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    listing_sha256="sha-unique",
                    name="Unique",
                    observed_at=datetime(2025, 1, 3, 12, 0, 0),
                ),
            ]
        )
        test_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/listing-sha-duplicate")
    def listing_sha_duplicate_endpoint(db: Session = Depends(get_session)):
        return duplicate_report(db)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry/listing-sha-duplicate")
        assert response.status_code == 200
        payload = response.json()
        assert payload["duplicate_count"] == 1
        assert payload["total_rows"] == 3
        duplicate = payload["duplicates"][0]
        assert duplicate["listing_sha256"] == "sha-duplicate"
        assert set(duplicate["server_ids"]) == {"server-a", "server-b"}

    print("PASS")