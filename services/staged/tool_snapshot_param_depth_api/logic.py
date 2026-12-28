"""logic.py -- the service's data/computation layer (one concern, one file).

Computes parameter-depth statistics from the real application snapshot table.
The database is accessed through the application's SQLAlchemy session and
model layer; JSON array lengths are calculated in Python so the query remains
portable across PostgreSQL and SQLite.
"""
from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


_BUCKETS = ("0-2", "3-5", "6-10", "11+")


def _parameter_count(value: Any) -> int:
    """Return the number of names in a parameter_names JSON array."""
    if value is None:
        return 0
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return 0
        if isinstance(decoded, (list, tuple)):
            return len(decoded)
    return 0


def _bucket_for(count: int) -> str:
    if count <= 2:
        return "0-2"
    if count <= 5:
        return "3-5"
    if count <= 10:
        return "6-10"
    return "11+"


def tool_snapshot_param_depth(db: Session) -> Dict[str, Any]:
    """Build per-date and overall parameter-depth statistics."""
    rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.param_names,
        )
    ).all()

    grouped: Dict[Any, List[Any]] = defaultdict(list)
    all_counts: List[int] = []
    all_tools: set[Any] = set()

    for read_date, tool_name, param_names in rows:
        count = _parameter_count(param_names)
        grouped[read_date].append((tool_name, count))
        all_counts.append(count)
        all_tools.add(tool_name)

    per_date: List[Dict[str, Any]] = []
    for read_date in sorted(grouped, key=lambda value: str(value)):
        date_rows = grouped[read_date]
        date_counts = [count for _, count in date_rows]
        date_tools: Dict[Any, int] = {}
        for tool_name, count in date_rows:
            # A tool can occur in more than one snapshot. Keep one bucket per
            # distinct tool, using the largest observed parameter set.
            date_tools[tool_name] = max(date_tools.get(tool_name, 0), count)

        bucket_counts = {bucket: 0 for bucket in _BUCKETS}
        for count in date_tools.values():
            bucket_counts[_bucket_for(count)] += 1

        per_date.append(
            {
                "read_date": read_date,
                "snapshots": len(date_rows),
                "tools": len(date_tools),
                "avg_params": round(sum(date_counts) / len(date_counts), 2)
                if date_counts
                else 0.0,
                "max_params": max(date_counts) if date_counts else 0,
                "buckets": [
                    {"bucket": bucket, "tools": bucket_counts[bucket]}
                    for bucket in _BUCKETS
                ],
            }
        )

    return {
        "per_date": per_date,
        "totals": {
            "snapshots": len(all_counts),
            "tools": len(all_tools),
            "avg_params": round(sum(all_counts) / len(all_counts), 2)
            if all_counts
            else 0.0,
        },
    }


def compute_param_depth(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the parameter-depth computation."""
    return tool_snapshot_param_depth(db)


def param_depth_report(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the parameter-depth computation."""
    return tool_snapshot_param_depth(db)


def get_tool_snapshot_param_depth(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the parameter-depth computation."""
    return tool_snapshot_param_depth(db)


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    local_app = FastAPI()

    def override_session():
        with session_factory() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_session

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=1,
                    read_date="2025-01-01",
                    tool_name="empty_tool",
                    param_names=[],
                    observed_at=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=1,
                    read_date="2025-01-01",
                    tool_name="two_param_tool",
                    param_names=["a", "b"],
                    observed_at=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=1,
                    read_date="2025-01-02",
                    tool_name="four_param_tool",
                    param_names=["a", "b", "c", "d"],
                    observed_at=datetime(2025, 1, 2),
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=1,
                    read_date="2025-01-02",
                    tool_name="many_param_tool",
                    param_names=list(range(12)),
                    observed_at=datetime(2025, 1, 2),
                ),
            ]
        )
        session.commit()

        result = tool_snapshot_param_depth(session)

    assert len(result["per_date"]) == 2
    assert all(
        sum(bucket["tools"] for bucket in item["buckets"]) == item["tools"]
        for item in result["per_date"]
    )
    assert result["totals"]["avg_params"] == 4.5
    print("PASS")