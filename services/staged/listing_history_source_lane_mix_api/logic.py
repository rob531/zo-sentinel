"""Data and computation layer for listing-history source/lane mix."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Sequence, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory


PairKey = Tuple[Any, Any]


def _median(values: Sequence[Any]) -> Any:
    """Return a portable median for scalar or temporal values."""
    if not values:
        return None

    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]

    left, right = ordered[middle - 1], ordered[middle]
    if isinstance(left, datetime) and isinstance(right, datetime):
        return left + (right - left) / 2
    if isinstance(left, date) and isinstance(right, date):
        return left + timedelta(days=(right - left).days / 2)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return (left + right) / 2
    return left


def listing_history_source_lane_mix(db: Session) -> List[Dict[str, Any]]:
    """Return distinct-server counts and observation statistics per source/lane."""
    count_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            McpListingHistory.lane,
            func.count(func.distinct(McpListingHistory.server_id)),
        )
        .group_by(McpListingHistory.registry_source, McpListingHistory.lane)
    ).all()

    observation_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            McpListingHistory.lane,
            McpListingHistory.observed_at,
        )
    ).all()

    observations: Dict[PairKey, List[Any]] = {}
    for registry_source, lane, observed_at in observation_rows:
        observations.setdefault((registry_source, lane), []).append(observed_at)

    pairs: List[Dict[str, Any]] = []
    for registry_source, lane, count in count_rows:
        timestamps = observations.get((registry_source, lane), [])
        pairs.append(
            {
                "registry_source": registry_source,
                "lane": lane,
                "server_count": int(count),
                "median_observed_at": _median(timestamps),
                "latest_observed_at": max(timestamps) if timestamps else None,
            }
        )

    pairs.sort(
        key=lambda pair: (
            -pair["server_count"],
            pair["registry_source"] or "",
            pair["lane"] or "",
        )
    )
    return pairs


source_lane_mix = listing_history_source_lane_mix
get_source_lane_mix = listing_history_source_lane_mix


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="sha-a",
                    name="first",
                    registry_source="github",
                    changed_fields="[]",
                    lane="fast",
                    observed_at=datetime(2024, 1, 1, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="sha-b",
                    name="second",
                    registry_source="github",
                    changed_fields="[]",
                    lane="fast",
                    observed_at=datetime(2024, 1, 2, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="sha-c",
                    name="third",
                    registry_source="npm",
                    changed_fields="[]",
                    lane="slow",
                    observed_at=datetime(2024, 1, 3, 12, 0, 0),
                ),
                McpListingHistory(
                    server_id="server-d",
                    listing_sha256="sha-d",
                    name="fourth",
                    registry_source="github",
                    changed_fields="[]",
                    lane="slow",
                    observed_at=datetime(2024, 1, 4, 12, 0, 0),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/registry/listing-history/source-lane-mix")
    def source_lane_mix_endpoint(session: Session = Depends(get_session)):
        rows = listing_history_source_lane_mix(session)
        return {
            "total_pairs": len(rows),
            "pairs": [
                {
                    "registry_source": row["registry_source"],
                    "lane": row["lane"],
                    "server_count": row["server_count"],
                    "latest_observed_at": row["latest_observed_at"],
                }
                for row in rows
            ],
        }

    with TestClient(test_app) as client:
        response = client.get("/api/registry/listing-history/source-lane-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_pairs"] == 3
        assert any(
            pair["registry_source"] == "github"
            and pair["lane"] == "fast"
            and pair["server_count"] == 2
            for pair in payload["pairs"]
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()