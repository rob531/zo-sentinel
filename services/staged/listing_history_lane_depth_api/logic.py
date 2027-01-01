"""Logic for listing-history lane-depth reporting."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _timestamp_text(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def listing_history_lane_depth(db: Session) -> Dict[str, Any]:
    """Return lane and registry coverage over the real listing-history table."""
    lane_expr = func.coalesce(McpListingHistory.lane, "unknown")
    registry_expr = func.coalesce(McpListingHistory.registry_source, "unknown")

    lane_rows = db.execute(
        select(
            lane_expr.label("lane"),
            func.count(McpListingHistory.id).label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
            func.count(func.distinct(McpListingHistory.listing_sha256)).label(
                "distinct_listing_sha256"
            ),
            func.max(McpListingHistory.observed_at).label("latest_observed_at"),
        )
        .group_by(lane_expr)
        .order_by(lane_expr)
    ).all()

    registry_rows = db.execute(
        select(
            registry_expr.label("registry_source"),
            func.count(McpListingHistory.id).label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
        )
        .group_by(registry_expr)
        .order_by(registry_expr)
    ).all()

    single_observation_rows = db.execute(
        select(
            McpListingHistory.server_id,
            func.count(
                func.distinct(func.coalesce(McpListingHistory.lane, "unknown"))
            ).label("lane_count"),
        )
        .where(McpListingHistory.server_id.is_not(None))
        .group_by(McpListingHistory.server_id)
    ).all()

    return {
        "total_rows": sum(int(row.rows) for row in lane_rows),
        "by_lane": [
            {
                "lane": str(row.lane),
                "rows": int(row.rows),
                "distinct_servers": int(row.distinct_servers),
                "distinct_listing_sha256": int(row.distinct_listing_sha256),
                "latest_observed_at": _timestamp_text(row.latest_observed_at),
            }
            for row in lane_rows
        ],
        "by_registry_source": [
            {
                "registry_source": str(row.registry_source),
                "rows": int(row.rows),
                "distinct_servers": int(row.distinct_servers),
            }
            for row in registry_rows
        ],
        "single_observation_servers": sum(
            1 for row in single_observation_rows if int(row.lane_count) == 1
        ),
    }


def get_lane_depth(db: Session) -> Dict[str, Any]:
    return listing_history_lane_depth(db)


def build_lane_depth_report(db: Session) -> Dict[str, Any]:
    return listing_history_lane_depth(db)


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

    with Session(engine) as db:
        db.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="listing-1",
                    name="one",
                    registry_source="registry-a",
                    url="https://example.test/1",
                    description="one",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 1, 1, 0, 0),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-2",
                    listing_sha256="listing-2",
                    name="two",
                    registry_source="registry-b",
                    url="https://example.test/2",
                    description="two",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 2, 1, 0, 0),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-3",
                    listing_sha256="listing-3",
                    name="three",
                    registry_source="registry-a",
                    url="https://example.test/3",
                    description="three",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 3, 1, 0, 0),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-1",
                    listing_sha256="listing-4",
                    name="four",
                    registry_source="registry-a",
                    url="https://example.test/4",
                    description="four",
                    changed_fields="name",
                    lane="beta",
                    observed_at=datetime(2024, 1, 4, 1, 0, 0),
                ),
                McpListingHistory(
                    id=5,
                    server_id="server-4",
                    listing_sha256="listing-5",
                    name="five",
                    registry_source="registry-b",
                    url="https://example.test/5",
                    description="five",
                    changed_fields="name",
                    lane="beta",
                    observed_at=datetime(2024, 1, 5, 1, 0, 0),
                ),
                McpListingHistory(
                    id=6,
                    server_id="server-5",
                    listing_sha256="listing-6",
                    name="six",
                    registry_source="registry-b",
                    url="https://example.test/6",
                    description="six",
                    changed_fields="name",
                    lane=None,
                    observed_at=datetime(2024, 1, 6, 1, 0, 0),
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()

        @test_app.get("/api/registry/listings/lane-depth")
        def lane_depth_endpoint(session=Depends(get_session)):
            return listing_history_lane_depth(session)

        test_app.dependency_overrides[get_session] = lambda: db

        with TestClient(test_app) as client:
            response = client.get("/api/registry/listings/lane-depth")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_rows"] == 6
            assert any(
                bucket["lane"] == "alpha" and bucket["rows"] == 3
                for bucket in payload["by_lane"]
            )
            assert any(
                bucket["lane"] == "alpha" and bucket["distinct_servers"] == 3
                for bucket in payload["by_lane"]
            )
            assert any(
                bucket["lane"] == "unknown" and bucket["rows"] == 1
                for bucket in payload["by_lane"]
            )

    print("PASS")


if __name__ == "__main__":
    _self_test()