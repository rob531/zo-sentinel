"""logic.py -- data/computation layer for tool_param_count_bands_api.

Provides a deterministic histogram of tool parameter list lengths, bucketed into
fixed bands and accompanied by total row and distinct server counts.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


_BANDS = [
    ("0", lambda n: n == 0),
    ("1", lambda n: n == 1),
    ("2-3", lambda n: 2 <= n <= 3),
    ("4-7", lambda n: 4 <= n <= 7),
    ("8+", lambda n: n >= 8),
]


def _bucket(count: int) -> str:
    """Return the band label for a given param count."""
    for label, predicate in _BANDS:
        if predicate(count):
            return label
    # Should never happen because bands cover all non‑negative ints
    raise ValueError(f"Unbucketed count: {count}")


def tool_param_count_bands(db: Session) -> Dict:
    """
    Compute the histogram of tool parameter list lengths.

    Returns a dict matching the contract shape:
    {
        "bands": [
            {"band": str, "count": int, "min_params": int, "max_params": int},
            ...
        ],
        "total_tool_rows": int,
        "total_distinct_servers": int,
    }
    """
    # Pull the needed columns; param_names is stored as JSON (list) or NULL.
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
        )
    ).all()

    # Initialise band aggregates.
    band_stats: Dict[str, Dict[str, int]] = {
        label: {"count": 0, "min_params": None, "max_params": None}
        for label, _ in _BANDS
    }

    total_tool_rows = 0
    distinct_servers = set()

    for server_id, param_names in rows:
        total_tool_rows += 1
        distinct_servers.add(server_id)

        # param_names may be None or a list; treat None/empty as length 0.
        length = len(param_names) if param_names else 0
        band = _bucket(length)

        stats = band_stats[band]
        stats["count"] += 1
        # Update min/max, handling the first occurrence.
        if stats["min_params"] is None or length < stats["min_params"]:
            stats["min_params"] = length
        if stats["max_params"] is None or length > stats["max_params"]:
            stats["max_params"] = length

    # Ensure every band has deterministic min/max values (0 when count is 0).
    for stats in band_stats.values():
        if stats["count"] == 0:
            stats["min_params"] = 0
            stats["max_params"] = 0

    # Build ordered list of band dicts.
    bands_list: List[Dict] = [
        {
            "band": label,
            "count": band_stats[label]["count"],
            "min_params": band_stats[label]["min_params"],
            "max_params": band_stats[label]["max_params"],
        }
        for label, _ in _BANDS
    ]

    return {
        "bands": bands_list,
        "total_tool_rows": total_tool_rows,
        "total_distinct_servers": len(distinct_servers),
    }