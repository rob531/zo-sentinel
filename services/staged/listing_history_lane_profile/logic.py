"""logic.py -- the service's data/computation layer (one concern, one file).

Pure functions over the real app.db session and app.models ORM classes.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def lane_profile(db: Session) -> Dict[str, object]:
    """Compute listing-history counts and observation bounds per lane."""
    normalized_lane = case(
        (
            or_(
                McpListingHistory.lane.is_(None),
                McpListingHistory.lane == "",
            ),
            "unknown",
        ),
        else_=McpListingHistory.lane,
    )

    rows = db.execute(
        select(
            normalized_lane.label("lane"),
            func.count(McpListingHistory.id).label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label("servers"),
            func.count(func.distinct(McpListingHistory.listing_sha256)).label(
                "distinct_listings"
            ),
            func.min(McpListingHistory.observed_at).label("first_observed_at"),
            func.max(McpListingHistory.observed_at).label("last_observed_at"),
        )
        .group_by(normalized_lane)
        .order_by(normalized_lane)
    ).all()

    lanes: List[Dict[str, object]] = []
    for row in rows:
        values = row._mapping
        lanes.append(
            {
                "lane": values["lane"],
                "rows": int(values["rows"]),
                "servers": int(values["servers"]),
                "distinct_listings": int(values["distinct_listings"]),
                "first_observed_at": values["first_observed_at"],
                "last_observed_at": values["last_observed_at"],
            }
        )

    totals = db.execute(
        select(
            func.count(McpListingHistory.id),
            func.count(func.distinct(McpListingHistory.server_id)),
        )
    ).one()

    return {
        "lanes": lanes,
        "total_rows": int(totals[0]),
        "total_servers": int(totals[1]),
    }


listing_history_lane_profile = lane_profile
compute_lane_profile = lane_profile
get_lane_profile = lane_profile


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpListingHistory(
                    server_id="shared-server",
                    listing_sha256="listing-alpha-1",
                    name="Alpha One",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 1, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="alpha-server",
                    listing_sha256="listing-alpha-2",
                    name="Alpha Two",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 2, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="shared-server",
                    listing_sha256="listing-beta-1",
                    name="Beta One",
                    lane="beta",
                    observed_at=datetime(2024, 1, 3, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="gamma-server",
                    listing_sha256="listing-gamma-1",
                    name="Gamma One",
                    lane="gamma",
                    observed_at=datetime(2024, 1, 4, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="gamma-server-2",
                    listing_sha256="listing-gamma-2",
                    name="Gamma Two",
                    lane="gamma",
                    observed_at=datetime(2024, 1, 5, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="unknown-server",
                    listing_sha256="listing-unknown-1",
                    name="Unknown",
                    lane=None,
                    observed_at=datetime(2024, 1, 6, 12, 0, 0),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/listing-history/lane-profile")
    def listing_history_lane_profile_route(db: Session = Depends(get_session)):
        return lane_profile(db)

    with TestClient(that_app) as client:
        response = client.get("/api/listing-history/lane-profile")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["lanes"]) == 4
        unknown = next(lane for lane in payload["lanes"] if lane["lane"] == "unknown")
        assert unknown["rows"] == 1

    with SessionLocal() as db:
        repeated_lanes = db.execute(
            select(McpListingHistory.lane).where(
                McpListingHistory.server_id == "shared-server"
            )
        ).scalars().all()
        assert len(set(repeated_lanes)) == 2

    print("PASS")