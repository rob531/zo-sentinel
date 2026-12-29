"""logic.py -- data/computation layer for tool_snapshot_param_names_coverage_api.

Provides functions to fetch MCP tool‑list snapshot rows and compute a coverage
report over their `param_names` field.
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpToolListSnapshot


def fetch_snapshot_rows(db: Session) -> List[Dict[str, Any]]:
    """Return a list of dicts for each tool‑list snapshot whose server is known.

    Each dict contains:
        - id
        - server_id
        - tool_name
        - param_names (as a Python list)
    """
    stmt = (
        select(McpToolListSnapshot)
        .join(
            McpServerRegistry,
            McpToolListSnapshot.server_id == McpServerRegistry.server_id,
        )
    )
    snapshots = db.execute(stmt).scalars().all()
    rows: List[Dict[str, Any]] = []
    for snap in snapshots:
        raw = snap.param_names
        # `param_names` may be stored as a list or as a JSON string.
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = []
        else:
            parsed = raw or []
        rows.append(
            {
                "id": snap.id,
                "server_id": snap.server_id,
                "tool_name": snap.tool_name,
                "param_names": parsed,
            }
        )
    return rows


def compute_param_coverage(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute coverage statistics over a list of snapshot rows.

    Returns a dict with:
        - total_snapshots
        - distinct_tools
        - distinct_servers
        - empty_param_names
        - histogram: list of {bucket, count}
        - top_params: list of {name, count}
    """
    total_snapshots = len(rows)
    distinct_tools = len({r["tool_name"] for r in rows})
    distinct_servers = len({r["server_id"] for r in rows})
    empty_param_names = sum(1 for r in rows if not r["param_names"])

    # Histogram buckets
    bucket_counts = {"0": 0, "1": 0, "2-3": 0, "4-8": 0, "9+": 0}
    for r in rows:
        n = len(r["param_names"])
        if n == 0:
            bucket_counts["0"] += 1
        elif n == 1:
            bucket_counts["1"] += 1
        elif 2 <= n <= 3:
            bucket_counts["2-3"] += 1
        elif 4 <= n <= 8:
            bucket_counts["4-8"] += 1
        else:
            bucket_counts["9+"] += 1

    histogram = [{"bucket": b, "count": c} for b, c in bucket_counts.items()]

    # Top parameter names
    counter: Counter[str] = Counter()
    for r in rows:
        counter.update(r["param_names"])
    top_params = [
        {"name": name, "count": cnt}
        for name, cnt in sorted(counter.items(), key=lambda x: (-x[1], x[0]))
    ]

    return {
        "total_snapshots": total_snapshots,
        "distinct_tools": distinct_tools,
        "distinct_servers": distinct_servers,
        "empty_param_names": empty_param_names,
        "histogram": histogram,
        "top_params": top_params,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        future=True,
    )
    from app.db import Base  # type: ignore

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Dependency override for the test
    def test_session() -> Session:
        return SessionLocal()

    # Seed data
    with SessionLocal() as db:
        # Server registry entry (required for FK validity)
        server = McpServerRegistry(
            server_id=1,
            name="test-server",
            url="https://example.com",
            registry_source="test",
        )
        db.add(server)

        # Snapshot rows
        snap1 = McpToolListSnapshot(
            id=1,
            server_id=1,
            read_date=datetime.utcnow(),
            tool_name="tool-A",
            title="Tool A v1",
            param_names=["paramX", "paramY"],
        )
        snap2 = McpToolListSnapshot(
            id=2,
            server_id=1,
            read_date=datetime.utcnow(),
            tool_name="tool-B",
            title="Tool B v1",
            param_names=[],
        )
        snap3 = McpToolListSnapshot(
            id=3,
            server_id=1,
            read_date=datetime.utcnow(),
            tool_name="tool-A",
            title="Tool A v2",
            param_names=["paramX"],
        )
        db.add_all([snap1, snap2, snap3])
        db.commit()

        rows = fetch_snapshot_rows(db)
        report = compute_param_coverage(rows)

        assert report["total_snapshots"] == 3
        assert report["empty_param_names"] == 1
        assert report["top_params"][0]["name"] == "paramX"
        print("PASS")