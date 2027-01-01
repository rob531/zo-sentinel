"""services/staged/listing_history_lane_shift_api/logic.py

Data/computation layer for the *listing_history_lane_shift_api* service.

Provides a pure function that operates on a SQLAlchemy ``Session`` and
returns a JSON‑serialisable structure describing lane‑shift activity over a
recent time window.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def lane_shift_summary(
    db: Session,
    *,
    days: int = 30,
    registry_source: Optional[str] = None,
) -> Dict:
    """
    Compute lane‑shift statistics for the past ``days`` days (default 30).

    Parameters
    ----------
    db:
        Active SQLAlchemy session (provided by ``app.db.get_session``).
    days:
        Number of days to look back from ``datetime.utcnow()``.
        Must be between 1 and 365 inclusive; values outside are clamped.
    registry_source:
        Optional filter on ``McpListingHistory.registry_source``.

    Returns
    -------
    dict
        JSON‑serialisable mapping matching the service contract:

        {
            "days": <int>,
            "lanes": [
                {
                    "lane": <str>,
                    "distinct_servers": <int>,
                    "observation_count": <int>,
                    "changed_observation_count": <int>,
                    "top_servers": [
                        {
                            "server_id": <str>,
                            "observations": <int>,
                            "distinct_listing_sha256": <int>,
                        },
                        ...
                    ],
                },
                ...
            ],
            "registry_sources": [
                {
                    "registry_source": <str>,
                    "distinct_servers": <int>,
                },
                ...
            ],
            "generated_at": <iso8601 str>,
        }
    """
    # ------------------------------------------------------------------ #
    # Parameter normalisation
    # ------------------------------------------------------------------ #
    days = max(1, min(int(days), 365))
    start_ts = datetime.utcnow() - timedelta(days=days)

    # ------------------------------------------------------------------ #
    # Base filter clause
    # ------------------------------------------------------------------ #
    base_filter = [
        McpListingHistory.observed_at >= start_ts,
    ]
    if registry_source is not None:
        base_filter.append(McpListingHistory.registry_source == registry_source)

    # ------------------------------------------------------------------ #
    # Lane‑level aggregates
    # ------------------------------------------------------------------ #
    lane_rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count().label("observation_count"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
            func.sum(
                case(
                    [(McpListingHistory.changed_fields != None, 1)], else_=0
                )
            ).label("changed_observation_count"),
        )
        .where(*base_filter)
        .group_by(McpListingHistory.lane)
    ).all()

    # ------------------------------------------------------------------ #
    # Server‑level aggregates per lane (for top_servers)
    # ------------------------------------------------------------------ #
    server_rows = db.execute(
        select(
            McpListingHistory.lane,
            McpListingHistory.server_id,
            func.count().label("observations"),
            func.count(func.distinct(McpListingHistory.listing_sha256)).label(
                "distinct_listing_sha256"
            ),
        )
        .where(*base_filter)
        .group_by(McpListingHistory.lane, McpListingHistory.server_id)
    ).all()

    # Organise server rows by lane
    servers_by_lane: Dict[Optional[str], List[Dict]] = {}
    for lane, server_id, observations, distinct_sha in server_rows:
        lane_key = lane or ""
        servers_by_lane.setdefault(lane_key, []).append(
            {
                "server_id": server_id,
                "observations": int(observations),
                "distinct_listing_sha256": int(distinct_sha),
            }
        )

    # Sort each lane's server list by observations descending
    for lst in servers_by_lane.values():
        lst.sort(key=lambda x: x["observations"], reverse=True)

    # ------------------------------------------------------------------ #
    # Registry‑source aggregates
    # ------------------------------------------------------------------ #
    source_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
        )
        .where(*base_filter)
        .group_by(McpListingHistory.registry_source)
    ).all()

    # ------------------------------------------------------------------ #
    # Assemble final payload
    # ------------------------------------------------------------------ #
    lanes: List[Dict] = []
    for lane, obs_cnt, distinct_srv, changed_cnt in lane_rows:
        lane_key = lane or ""
        lanes.append(
            {
                "lane": lane_key,
                "distinct_servers": int(distinct_srv),
                "observation_count": int(obs_cnt),
                "changed_observation_count": int(changed_cnt or 0),
                "top_servers": servers_by_lane.get(lane_key, []),
            }
        )

    # Sort lanes as required: distinct_servers desc, then lane asc
    lanes.sort(
        key=lambda x: (-x["distinct_servers"], x["lane"] or "")
    )

    registry_sources = [
        {
            "registry_source": src or "",
            "distinct_servers": int(cnt),
        }
        for src, cnt in source_rows
    ]

    return {
        "days": days,
        "lanes": lanes,
        "registry_sources": registry_sources,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }