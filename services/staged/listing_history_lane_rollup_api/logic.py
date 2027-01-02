"""logic.py -- listing-history lane rollups over the real application database."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import String, Text, case, cast, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_history_lane_rollup(db: Session) -> Dict[str, Any]:
    """Build per-lane listing-history counts and observation timestamps."""
    changed_expression = (
        func.length(func.coalesce(cast(McpListingHistory.changed_fields, Text), "")) > 0
    )

    rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count(McpListingHistory.id),
            func.count(distinct(McpListingHistory.server_id)),
            func.count(distinct(McpListingHistory.listing_sha256)),
            func.sum(case((changed_expression, 1), else_=0)),
            func.max(McpListingHistory.observed_at),
        )
        .group_by(McpListingHistory.lane)
        .order_by(McpListingHistory.lane)
    ).all()

    lanes = [
        {
            "lane": lane,
            "rows": int(row_count or 0),
            "distinct_servers": int(distinct_servers or 0),
            "distinct_listing_sha256": int(distinct_listing_sha256 or 0),
            "changed_rows": int(changed_rows or 0),
            "latest_observed_at": latest_observed_at,
        }
        for lane, row_count, distinct_servers, distinct_listing_sha256, changed_rows, latest_observed_at in rows
    ]

    total_rows = int(
        db.execute(select(func.count(McpListingHistory.id))).scalar() or 0
    )
    total_servers = int(
        db.execute(
            select(func.count(distinct(McpListingHistory.server_id)))
        ).scalar()
        or 0
    )

    return {
        "lanes": lanes,
        "totals": {
            "lanes": len(lanes),
            "rows": total_rows,
            "servers": total_servers,
        },
    }


# Compatibility aliases for callers using the shorter service-specific names.
lane_rollup = listing_history_lane_rollup
rollup_lane_history = listing_history_lane_rollup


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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/listing-history/lane/rollup")
    def rollup_endpoint(session: Session = Depends(get_session)):
        return listing_history_lane_rollup(session)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    lane="alpha",
                    server_id="server-a",
                    listing_sha256="sha-a",
                    name="Alpha",
                    changed_fields="name",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    lane="alpha",
                    server_id="server-a",
                    listing_sha256="sha-b",
                    name="Alpha",
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    lane="beta",
                    server_id="server-b",
                    listing_sha256="sha-c",
                    name="Beta",
                    observed_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/listing-history/lane/rollup")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["lanes"]) == 2
        alpha = next(lane for lane in payload["lanes"] if lane["lane"] == "alpha")
        assert alpha["changed_rows"] == 1

    print("PASS")