"""logic.py -- data/computation for tool_param_count_profile_api.

Provides a pure function that operates on a SQLAlchemy Session and returns the
parameter‑count profile for tool snapshots observed within the last *days*
days.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _bucket_label(count: int) -> str:
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count == 2:
        return "2"
    if 3 <= count <= 5:
        return "3-5"
    if 6 <= count <= 10:
        return "6-10"
    return "11+"


def param_count_profile(db: Session, days: int) -> Dict:
    """Return the parameter‑count profile for tool snapshots.

    The result shape matches the contract expected by the router:

    {
        "days": int,
        "total_snapshots": int,
        "buckets": [
            {
                "bucket": str,
                "snapshot_count": int,
                "server_count": int,
                "tool_count": int,
            },
            ...
        ],
        "top_tools": [
            {
                "tool_name": str,
                "param_count": int,
                "server_count": int,
            },
            ...
        ],
    }
    """
    cutoff = datetime.utcnow() - timedelta(days=days)

    rows = (
        db.query(
            McpToolListSnapshot.id,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.param_names,
        )
        .filter(McpToolListSnapshot.observed_at >= cutoff)
        .all()
    )

    total_snapshots = len(rows)

    # bucket aggregation
    bucket_stats: Dict[str, Dict[str, set]] = {}
    for _, server_id, tool_name, param_names in rows:
        # param_names is stored as JSON (list) – ensure we have a list
        param_list = param_names or []
        if not isinstance(param_list, list):
            # SQLite may return a string; attempt to eval safely
            try:
                import json

                param_list = json.loads(param_list)
                if not isinstance(param_list, list):
                    param_list = []
            except Exception:
                param_list = []
        count = len(param_list)
        bucket = _bucket_label(count)

        stats = bucket_stats.setdefault(
            bucket, {"snapshot_ids": set(), "servers": set(), "tools": set()}
        )
        stats["snapshot_ids"].add(_)
        stats["servers"].add(server_id)
        stats["tools"].add(tool_name)

    buckets: List[Dict] = []
    for bucket, stats in sorted(bucket_stats.items()):
        buckets.append(
            {
                "bucket": bucket,
                "snapshot_count": len(stats["snapshot_ids"]),
                "server_count": len(stats["servers"]),
                "tool_count": len(stats["tools"]),
            }
        )

    # top tools by maximum parameter count
    tool_agg: Dict[str, Dict] = {}
    for _, server_id, tool_name, param_names in rows:
        param_list = param_names or []
        if not isinstance(param_list, list):
            try:
                import json

                param_list = json.loads(param_list)
                if not isinstance(param_list, list):
                    param_list = []
            except Exception:
                param_list = []
        count = len(param_list)

        agg = tool_agg.setdefault(
            tool_name, {"max_param": 0, "servers": set()}
        )
        if count > agg["max_param"]:
            agg["max_param"] = count
        agg["servers"].add(server_id)

    top_tools = sorted(
        [
            {
                "tool_name": tn,
                "param_count": data["max_param"],
                "server_count": len(data["servers"]),
            }
            for tn, data in tool_agg.items()
        ],
        key=lambda x: x["param_count"],
        reverse=True,
    )[:10]

    return {
        "days": days,
        "total_snapshots": total_snapshots,
        "buckets": buckets,
        "top_tools": top_tools,
    }


# Dependency injection helper for FastAPI routers
def get_profile(days: int):
    def _inner(db: Session = get_session()):
        return param_count_profile(db, days)

    return _inner