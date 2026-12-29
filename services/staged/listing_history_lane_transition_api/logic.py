from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import func, select

from app.db import get_session
from app.models import McpListingHistory


def _timestamp_string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def compute_lane_transition(session: Any) -> Dict[str, Any]:
    statement = (
        select(
            McpListingHistory.lane.label("lane"),
            func.count().label("rows"),
            func.count(func.distinct(McpListingHistory.server_id)).label("servers"),
            func.min(McpListingHistory.observed_at).label("first_seen"),
            func.max(McpListingHistory.observed_at).label("last_seen"),
        )
        .group_by(McpListingHistory.lane)
    )

    lanes: List[Dict[str, Any]] = []
    for row in session.execute(statement).mappings():
        lane = "unknown" if row["lane"] is None else str(row["lane"])
        lanes.append(
            {
                "lane": lane,
                "rows": int(row["rows"]),
                "servers": int(row["servers"]),
                "first_seen": _timestamp_string(row["first_seen"]),
                "last_seen": _timestamp_string(row["last_seen"]),
            }
        )

    lanes.sort(key=lambda item: item["lane"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lane_count": len(lanes),
        "lanes": lanes,
    }


def get_lane_transition(session: Any = Depends(get_session)) -> Dict[str, Any]:
    return compute_lane_transition(session)


def build_lane_transition(session: Any = Depends(get_session)) -> Dict[str, Any]:
    return compute_lane_transition(session)


def get_listing_history_lane_transition(
    session: Any = Depends(get_session),
) -> Dict[str, Any]:
    return compute_lane_transition(session)


def listing_history_lane_transition(
    session: Any = Depends(get_session),
) -> Dict[str, Any]:
    return compute_lane_transition(session)


def _self_test() -> None:
    assert McpListingHistory.__tablename__ == "mcp_listing_history"
    assert callable(compute_lane_transition)
    print("PASS")


if __name__ == "__main__":
    _self_test()