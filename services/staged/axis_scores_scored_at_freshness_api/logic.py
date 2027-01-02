"""logic.py -- axis-score freshness computation over the real application data layer."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

_AGE_BANDS = ("lt_1d", "1_7d", "7_30d", "gt_30d")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_band(age_days: Optional[float]) -> Optional[str]:
    if age_days is None:
        return None
    if age_days < 1:
        return "lt_1d"
    if age_days < 7:
        return "1_7d"
    if age_days < 30:
        return "7_30d"
    return "gt_30d"


def _newest_by_axis(
    rows: Iterable[McpLlmAxisScore],
) -> Dict[str, Tuple[int, Optional[datetime]]]:
    newest: Dict[str, Tuple[int, Optional[datetime]]] = {
        axis: (0, None) for axis in AXIS_NAMES
    }

    for row in rows:
        if row.axis_name not in newest:
            continue
        count, current = newest[row.axis_name]
        scored_at = row.scored_at
        if scored_at is not None:
            scored_at = _as_utc(scored_at)
            if current is None or scored_at > current:
                current = scored_at
        newest[row.axis_name] = (count + 1, current)

    return newest


def _server_axis_times(
    rows: Iterable[McpLlmAxisScore],
) -> Dict[str, Dict[str, datetime]]:
    times: Dict[str, Dict[str, datetime]] = {}
    for row in rows:
        if row.axis_name not in AXIS_NAMES or row.scored_at is None:
            continue
        server_times = times.setdefault(row.server_id, {})
        scored_at = _as_utc(row.scored_at)
        previous = server_times.get(row.axis_name)
        if previous is None or scored_at > previous:
            server_times[row.axis_name] = scored_at
    return times


def get_axis_freshness(db: Session) -> Dict[str, object]:
    """Return per-axis score counts and age information.

    A server is considered stale when its overall-risk score is older than at
    least one of its other axis scores.
    """
    rows = list(db.execute(select(McpLlmAxisScore)).scalars().all())
    registry_rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.name)
    ).all()
    server_names = {
        server_id: name
        for server_id, name in registry_rows
    }

    newest = _newest_by_axis(rows)
    now = datetime.now(timezone.utc)
    axis_entries: List[Dict[str, object]] = []

    for axis_name in AXIS_NAMES:
        scored_count, newest_scored_at = newest[axis_name]
        age_days: Optional[float] = None
        if newest_scored_at is not None:
            age_days = (now - newest_scored_at).total_seconds() / 86400.0

        axis_entries.append(
            {
                "axis_name": axis_name,
                "scored_count": scored_count,
                "newest_scored_at": newest_scored_at,
                "age_days": age_days,
                "age_band": _age_band(age_days),
            }
        )

    server_axis_times = _server_axis_times(rows)
    stale_servers: List[str] = []
    for server_id, axis_times in server_axis_times.items():
        overall = axis_times.get("overall_risk")
        if overall is None:
            continue
        other_times = [
            timestamp
            for axis_name, timestamp in axis_times.items()
            if axis_name != "overall_risk"
        ]
        if other_times and overall < max(other_times):
            stale_servers.append(server_id)

    stale_servers.sort()
    stale_sample = [
        {
            "server_id": server_id,
            "name": server_names.get(server_id),
        }
        for server_id in stale_servers[:20]
    ]

    return {
        "axes": axis_entries,
        "stale_overall_servers": {
            "count": len(stale_servers),
            "sample": stale_sample,
        },
    }


def get_axis_scores_freshness(db: Session) -> Dict[str, object]:
    """Compatibility name for the axis freshness computation."""
    return get_axis_freshness(db)


def axis_scores_freshness(db: Session) -> Dict[str, object]:
    """Compatibility name for the axis freshness computation."""
    return get_axis_freshness(db)


def compute_axis_freshness(db: Session) -> Dict[str, object]:
    """Compatibility name for the axis freshness computation."""
    return get_axis_freshness(db)


if __name__ == "__main__":
    assert _age_band(0.99) == "lt_1d"
    assert _age_band(1.0) == "1_7d"
    assert _age_band(6.99) == "1_7d"
    assert _age_band(7.0) == "7_30d"
    assert _age_band(29.99) == "7_30d"
    assert _age_band(30.0) == "gt_30d"
    assert _age_band(None) is None
    print("PASS")