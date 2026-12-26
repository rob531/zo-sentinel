"""logic.py -- listing history SHA duplicate analysis over the real app database."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def get_duplicate_hashes(db: Session, days: int) -> List[Dict[str, object]]:
    """Return listing hashes observed on more than one distinct server."""
    if days <= 0:
        raise ValueError("days must be positive")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    listing_hash = McpListingHistory.listing_sha256
    server_id = McpListingHistory.server_id
    observed_at = McpListingHistory.observed_at

    rows = db.execute(
        select(
            listing_hash,
            func.count(func.distinct(server_id)),
            func.min(observed_at),
            func.max(observed_at),
        )
        .where(
            listing_hash.is_not(None),
            observed_at >= cutoff,
        )
        .group_by(listing_hash)
        .having(func.count(func.distinct(server_id)) > 1)
        .order_by(listing_hash)
    ).all()

    hashes = [row[0] for row in rows]
    if not hashes:
        return []

    server_rows = db.execute(
        select(listing_hash, server_id)
        .where(
            listing_hash.in_(hashes),
            observed_at >= cutoff,
        )
        .order_by(listing_hash, server_id)
    ).all()

    servers_by_hash: Dict[str, List[str]] = {}
    for hash_value, server_value in server_rows:
        servers_by_hash.setdefault(hash_value, [])
        if server_value not in servers_by_hash[hash_value]:
            servers_by_hash[hash_value].append(server_value)

    return [
        {
            "listing_sha256": hash_value,
            "server_count": int(server_count),
            "distinct_servers": servers_by_hash.get(hash_value, []),
            "first_seen": first_seen.isoformat(),
            "last_seen": last_seen.isoformat(),
        }
        for hash_value, server_count, first_seen, last_seen in rows
    ]


def find_duplicate_hashes(db: Session, days: int) -> List[Dict[str, object]]:
    """Compatibility name for callers using the finder-style API."""
    return get_duplicate_hashes(db, days)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)

    local_app = FastAPI()
    with Session(engine) as db:
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                McpListingHistory(
                    listing_sha256="aaa",
                    server_id="s1",
                    observed_at=now,
                ),
                McpListingHistory(
                    listing_sha256="aaa",
                    server_id="s2",
                    observed_at=now,
                ),
                McpListingHistory(
                    listing_sha256="bbb",
                    server_id="s1",
                    observed_at=now,
                ),
            ]
        )
        db.commit()

        def override_get_session():
            return db

        local_app.dependency_overrides[get_session] = override_get_session

        @local_app.get("/api/listing-history/sha-duplicates")
        def sha_duplicates(days: int = 30, session=Depends(get_session)):
            return {
                "days": days,
                "duplicate_hashes": get_duplicate_hashes(session, days),
            }

        with TestClient(local_app) as client:
            response = client.get(
                "/api/listing-history/sha-duplicates",
                params={"days": 30},
            )
            assert response.status_code == 200
            payload = response.json()
            assert len(payload["duplicate_hashes"]) == 1
            assert payload["duplicate_hashes"][0]["distinct_servers"] == [
                "s1",
                "s2",
            ]

    print("PASS")


if __name__ == "__main__":
    _self_test()