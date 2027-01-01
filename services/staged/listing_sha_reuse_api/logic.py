"""logic.py -- listing SHA reuse detection over the real listing history."""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _text(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def listing_sha_reuse(db: Session) -> Dict[str, Any]:
    """Return listing SHA values observed on more than one distinct server."""
    grouped = db.execute(
        select(
            McpListingHistory.listing_sha256,
            func.count(func.distinct(McpListingHistory.server_id)),
            func.count(),
            func.min(McpListingHistory.observed_at),
            func.max(McpListingHistory.observed_at),
            func.max(McpListingHistory.name),
        )
        .group_by(McpListingHistory.listing_sha256)
        .having(func.count(func.distinct(McpListingHistory.server_id)) > 1)
        .order_by(
            func.count().desc(),
            McpListingHistory.listing_sha256.asc(),
        )
    ).all()

    collisions: List[Dict[str, Any]] = []
    rows_involved = 0

    for sha, _server_count, row_count, first_seen, last_seen, name in grouped:
        server_ids = (
            db.execute(
                select(McpListingHistory.server_id)
                .where(McpListingHistory.listing_sha256 == sha)
                .distinct()
                .order_by(McpListingHistory.server_id.asc())
            )
            .scalars()
            .all()
        )
        rows_involved += int(row_count)
        collisions.append(
            {
                "listing_sha256": str(sha),
                "server_ids": [str(server_id) for server_id in server_ids],
                "name": _text(name),
                "first_seen": _text(first_seen),
                "last_seen": _text(last_seen),
            }
        )

    return {
        "collision_count": len(collisions),
        "rows_involved": rows_involved,
        "collisions": collisions,
    }


def get_listing_sha_reuse(db: Session) -> Dict[str, Any]:
    """Compatibility name for the listing SHA reuse report."""
    return listing_sha_reuse(db)


def listing_sha_reuse_report(db: Session) -> Dict[str, Any]:
    """Compatibility name for the listing SHA reuse report."""
    return listing_sha_reuse(db)


def _self_test() -> None:
    from datetime import datetime, timezone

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
    session_factory = sessionmaker(bind=engine)
    McpListingHistory.__table__.create(engine)

    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="shared-sha",
                    name="Shared listing",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    listing_sha256="shared-sha",
                    name="Shared listing",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    listing_sha256="unique-sha",
                    name="Unique listing",
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/listing-sha-reuse")
    def endpoint(db: Session = Depends(get_session)):
        return listing_sha_reuse(db)

    response = TestClient(local_app).get("/api/registry/listing-sha-reuse")
    assert response.status_code == 200
    payload = response.json()
    assert payload["collision_count"] == 1
    assert payload["rows_involved"] == 2
    assert payload["collisions"][0]["server_ids"] == ["server-a", "server-b"]
    print("PASS")


if __name__ == "__main__":
    _self_test()