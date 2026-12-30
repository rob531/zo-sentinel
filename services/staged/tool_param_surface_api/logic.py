"""logic.py -- data/computation layer for the tool_param_surface_api service.

Provides a read‑only summary of the tool‑parameter surface captured in
`mcp_tool_list_snapshots`.  All queries are performed via the real SQLAlchemy
ORM models from `app.models` and the session dependency from `app.db`.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Base, get_session  # noqa: F401  (exported for FastAPI overrides)
from app.models import McpToolListSnapshot


_BUCKETS = [
    ("0", lambda n: n == 0),
    ("1", lambda n: n == 1),
    ("2-3", lambda n: 2 <= n <= 3),
    ("4-7", lambda n: 4 <= n <= 7),
    ("8-15", lambda n: 8 <= n <= 15),
    ("16+", lambda n: n >= 16),
]


def _bucket_name(param_count: int) -> str:
    """Return the bucket label for a given parameter count."""
    for name, predicate in _BUCKETS:
        if predicate(param_count):
            return name
    # Should never happen because the last bucket catches all >=16
    return "unknown"


def get_param_surface_summary(db: Session, top_n: int = 5) -> Dict:
    """
    Compute a summary of the tool‑parameter surface.

    Returns a dict matching the contract:
    {
        "total_snapshots": int,
        "distinct_tools": int,
        "distinct_servers": int,
        "param_histogram": [
            {"bucket": str, "tools": int, "servers": int},
            ...
        ],
        "servers_with_zero_param_tools": int,
        "top_servers": [
            {"server_id": str, "tools": int, "params": int},
            ...
        ],
        "generated_at": str (ISO‑8601 UTC)
    }
    """
    rows = db.execute(select(McpToolListSnapshot)).scalars().all()

    total_snapshots = len(rows)
    distinct_tools = len({r.tool_name for r in rows})
    distinct_servers = len({r.server_id for r in rows})

    # histogram helpers
    hist_counts: Dict[str, Dict[str, object]] = defaultdict(
        lambda: {"tools": 0, "servers": set()}
    )
    zero_param_servers = set()

    # per‑server aggregation for top‑servers
    server_agg: Dict[str, Dict[str, int]] = defaultdict(lambda: {"tools": 0, "params": 0})

    for snap in rows:
        # param_names may be None or a JSON list; treat non‑list as empty
        param_names = snap.param_names if isinstance(snap.param_names, list) else []
        param_count = len(param_names)

        bucket = _bucket_name(param_count)
        hist_counts[bucket]["tools"] += 1
        hist_counts[bucket]["servers"].add(snap.server_id)

        if param_count == 0:
            zero_param_servers.add(snap.server_id)

        server_agg[snap.server_id]["tools"] += 1
        server_agg[snap.server_id]["params"] += param_count

    # build ordered histogram list
    param_histogram: List[Dict[str, int]] = []
    for bucket_name, _ in _BUCKETS:
        entry = hist_counts.get(bucket_name, {"tools": 0, "servers": set()})
        param_histogram.append(
            {
                "bucket": bucket_name,
                "tools": entry["tools"],
                "servers": len(entry["servers"]),
            }
        )

    # top servers by total param count
    sorted_servers = sorted(
        server_agg.items(),
        key=lambda item: item[1]["params"],
        reverse=True,
    )
    top_servers = [
        {
            "server_id": srv,
            "tools": data["tools"],
            "params": data["params"],
        }
        for srv, data in sorted_servers[:top_n]
    ]

    return {
        "total_snapshots": total_snapshots,
        "distinct_tools": distinct_tools,
        "distinct_servers": distinct_servers,
        "param_histogram": param_histogram,
        "servers_with_zero_param_tools": len(zero_param_servers),
        "top_servers": top_servers,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite DB, seeds it with four snapshots,
    # runs the summary logic and asserts the contract expectations.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # ------------------------------------------------------------------- #
    # Setup in‑memory DB with the real model metadata
    # ------------------------------------------------------------------- #
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)
    Base.metadata.create_all(engine)

    # ------------------------------------------------------------------- #
    # Seed data
    # ------------------------------------------------------------------- #
    now = datetime.now(timezone.utc)
    snapshots = [
        McpToolListSnapshot(
            id=1,
            read_date=now,
            server_id="A",
            tool_name="ToolA1",
            tool_sha256="sha1",
            param_names=["x"],
        ),
        McpToolListSnapshot(
            id=2,
            read_date=now,
            server_id="A",
            tool_name="ToolA2",
            tool_sha256="sha2",
            param_names=["x", "y"],
        ),
        McpToolListSnapshot(
            id=3,
            read_date=now,
            server_id="B",
            tool_name="ToolB1",
            tool_sha256="sha3",
            param_names=[],
        ),
        McpToolListSnapshot(
            id=4,
            read_date=now,
            server_id="C",
            tool_name="ToolC1",
            tool_sha256="sha4",
            param_names=[f"p{i}" for i in range(20)],
        ),
    ]

    with SessionLocal() as sess:
        sess.add_all(snapshots)
        sess.commit()

        summary = get_param_surface_summary(sess, top_n=10)

        # ---- Assertions ------------------------------------------------ #
        assert summary["total_snapshots"] == 4, "total_snapshots mismatch"
        assert summary["distinct_tools"] == 4, "distinct_tools mismatch"
        assert summary["distinct_servers"] == 3, "distinct_servers mismatch"

        # histogram tools sum must equal total snapshots
        hist_tools_sum = sum(b["tools"] for b in summary["param_histogram"])
        assert hist_tools_sum == summary["total_snapshots"], "histogram sum mismatch"

        # exactly one server has a zero‑param tool (server B)
        assert (
            summary["servers_with_zero_param_tools"] == 1
        ), "servers_with_zero_param_tools mismatch"

        # top servers must contain server C (the one with 20 params)
        top_ids = {srv["server_id"] for srv in summary["top_servers"]}
        assert "C" in top_ids, "server C not in top_servers"

    print("PASS")