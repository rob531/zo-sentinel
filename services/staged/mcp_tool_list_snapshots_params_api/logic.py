"""logic.py -- data/computation layer for mcp_tool_list_snapshots_params_api.

Provides a function that aggregates parameter‑name usage across all
McpToolListSnapshot rows.  The function is pure (Session → dict) so the
router can stay thin and tests can call it directly.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


def _parse_param_names(raw) -> List[str]:
    """Return a list of parameter names from the DB column.

    The column may be:
    * ``None`` – treat as empty list
    * a Python list – return as‑is
    * a JSON‑encoded string – decode it
    * any other truthy value – attempt ``json.loads`` then fallback to ``[]``
    """
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return []
    try:
        return json.loads(str(raw))
    except Exception:
        return []


def param_usage_distribution(
    db: Session,
    *,
    limit: int = 100,
    min_occurrences: int = 0,
) -> Dict:
    """Aggregate parameter‑name usage.

    Returns a mapping compatible with the router contract:

    {
        "params": [
            {
                "param": <name>,
                "occurrences": <snapshots containing the param>,
                "tools": <distinct tool_name count>,
                "servers": <distinct server_id count>,
                "last_observed_at": <ISO‑8601 timestamp>,
            },
            ...
        ],
        "total_params": <len(params after filtering)>,
        "total_snapshots": <total number of snapshots examined>,
    }

    ``limit`` caps the number of returned parameter entries (default 100,
    max 500). ``min_occurrences`` filters out parameters that appear in fewer
    snapshots than the given threshold.
    """
    if limit < 0:
        limit = 0
    if limit > 500:
        limit = 500

    # Gather raw rows – we need only the columns required for aggregation.
    rows = db.execute(
        select(
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    total_snapshots = len(rows)

    # Aggregation containers.
    agg: Dict[
        str,
        Dict[
            str,
            object,
        ],
    ] = defaultdict(
        lambda: {
            "occurrences": 0,
            "tools": set(),
            "servers": set(),
            "last_observed_at": None,  # datetime
        }
    )

    for param_raw, tool_name, server_id, observed_at in rows:
        param_list = _parse_param_names(param_raw)
        for param in param_list:
            entry = agg[param]
            entry["occurrences"] += 1
            entry["tools"].add(tool_name)
            entry["servers"].add(server_id)
            # Update most recent observed_at.
            if (
                entry["last_observed_at"] is None
                or observed_at > entry["last_observed_at"]
            ):
                entry["last_observed_at"] = observed_at

    # Apply filters.
    filtered_items = [
        (
            param,
            data["occurrences"],
            len(data["tools"]),
            len(data["servers"]),
            data["last_observed_at"],
        )
        for param, data in agg.items()
        if data["occurrences"] >= min_occurrences
    ]

    # Sort by occurrences descending, then param name.
    filtered_items.sort(key=lambda x: (-x[1], x[0]))

    # Enforce limit.
    limited = filtered_items[:limit]

    # Build final payload.
    params_payload = [
        {
            "param": param,
            "occurrences": occ,
            "tools": tools_cnt,
            "servers": servers_cnt,
            "last_observed_at": (
                last.isoformat()
                if isinstance(last, datetime)
                else None
            ),
        }
        for param, occ, tools_cnt, servers_cnt, last in limited
    ]

    return {
        "params": params_payload,
        "total_params": len(params_payload),
        "total_snapshots": total_snapshots,
    }


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite DB, creates the required tables,
    # seeds four McpToolListSnapshot rows, runs the aggregation and checks the
    # contract described in the task.
    from datetime import timezone, timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base  # Base is the declarative base used by the app
    from app.models import McpToolListSnapshot

    # ------------------------------------------------------------------- #
    # Setup in‑memory DB
    # ------------------------------------------------------------------- #
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    db = SessionLocal()

    # ------------------------------------------------------------------- #
    # Seed data
    # ------------------------------------------------------------------- #
    now = datetime.now(tz=timezone.utc)
    rows = [
        McpToolListSnapshot(
            id=1,
            server_id="srv-1",
            read_date=now - timedelta(days=2),
            tool_name="tool-A",
            title="Tool A v1",
            description="desc",
            param_names=["shared_param", "alpha"],
            annotations=None,
            tool_sha256="sha256-1",
            source="src",
            observed_at=now - timedelta(days=2),
        ),
        McpToolListSnapshot(
            id=2,
            server_id="srv-2",
            read_date=now - timedelta(days=1),
            tool_name="tool-B",
            title="Tool B v1",
            description="desc",
            param_names='["shared_param","beta"]',  # JSON string variant
            annotations=None,
            tool_sha256="sha256-2",
            source="src",
            observed_at=now - timedelta(days=1),
        ),
        McpToolListSnapshot(
            id=3,
            server_id="srv-1",
            read_date=now,
            tool_name="tool-C",
            title="Tool C v1",
            description="desc",
            param_names=["gamma"],
            annotations=None,
            tool_sha256="sha256-3",
            source="src",
            observed_at=now,
        ),
        McpToolListSnapshot(
            id=4,
            server_id="srv-3",
            read_date=now,
            tool_name="tool-D",
            title="Tool D v1",
            description="desc",
            param_names=None,  # No parameters for this snapshot
            annotations=None,
            tool_sha256="sha256-4",
            source="src",
            observed_at=now,
        ),
    ]

    for r in rows:
        db.add(r)
    db.commit()

    # ------------------------------------------------------------------- #
    # Execute logic
    # ------------------------------------------------------------------- #
    result = param_usage_distribution(db)

    # ------------------------------------------------------------------- #
    # Assertions per acceptance criteria
    # ------------------------------------------------------------------- #
    assert result["total_snapshots"] == 4, "expected 4 snapshots"
    # Find the shared parameter entry.
    shared_entry = next(
        (p for p in result["params"] if p["param"] == "shared_param"), None
    )
    assert shared_entry is not None, "shared_param missing"
    assert shared_entry["servers"] == 2, "shared_param should appear on 2 servers"
    print("PASS")