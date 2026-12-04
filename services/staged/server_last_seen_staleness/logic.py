"""logic.py -- data/computation for server_last_seen_staleness service.

Provides a pure function that operates over a SQLAlchemy Session to bucket
servers by how long ago they were last seen and to count stale servers per
registry source.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def server_last_seen_staleness(
    *,
    db: Session,
    hours: int,
) -> Dict[str, object]:
    """Return staleness statistics for the server registry.

    Args:
        db: SQLAlchemy Session.
        hours: Positive integer used only for the response payload.

    Returns:
        A dict with the shape:
        {
            "hours": int,
            "buckets": [
                {"bucket": "<1h", "count": int},
                {"bucket": "1-24h", "count": int},
                {"bucket": "1-7d", "count": int},
                {"bucket": ">7d", "count": int},
                {"bucket": "never", "count": int},
            ],
            "stale_by_source": [
                {"registry_source": str, "count": int},
                ...
            ],
            "total": int,
        }
    """
    now = datetime.utcnow()

    # Pull only the columns we need.
    rows = db.execute(
        select(McpServerRegistry.last_seen, McpServerRegistry.registry_source)
    ).all()

    # Initialise bucket counters.
    bucket_counts: Dict[str, int] = {
        "<1h": 0,
        "1-24h": 0,
        "1-7d": 0,
        ">7d": 0,
        "never": 0,
    }
    stale_by_source: Dict[str, int] = {}

    for last_seen, source in rows:
        if last_seen is None:
            bucket = "never"
        else:
            delta: timedelta = now - last_seen
            hours_ago = delta.total_seconds() / 3600

            if hours_ago < 1:
                bucket = "<1h"
            elif hours_ago < 24:
                bucket = "1-24h"
            elif hours_ago < 24 * 7:
                bucket = "1-7d"
            else:
                bucket = ">7d"

        bucket_counts[bucket] += 1

        # Stale servers are those with last_seen > 24h ago.
        if bucket in ("1-7d", ">7d"):
            src_key = source or "unknown"
            stale_by_source[src_key] = stale_by_source.get(src_key, 0) + 1

    total = sum(bucket_counts.values())

    buckets_list: List[Dict[str, object]] = [
        {"bucket": b, "count": bucket_counts[b]} for b in ["<1h", "1-24h", "1-7d", ">7d", "never"]
    ]
    stale_by_source_list: List[Dict[str, object]] = [
        {"registry_source": src, "count": cnt} for src, cnt in stale_by_source.items()
    ]

    return {
        "hours": hours,
        "buckets": buckets_list,
        "stale_by_source": stale_by_source_list,
        "total": total,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base  # type: ignore

    # In‑memory SQLite engine compatible with the app's model metadata.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed data.
    now = datetime.utcnow()
    test_rows = [
        # <1h ago
        McpServerRegistry(
            server_id="srv1",
            name="srv1",
            registry_source="srcA",
            url="http://example.com/1",
            risk_tier="low",
            verdict="ok",
            last_seen=now - timedelta(minutes=30),
            last_scanned=now - timedelta(minutes=30),
            first_seen=now - timedelta(days=10),
            scan_count=1,
        ),
        # 5h ago (1-24h)
        McpServerRegistry(
            server_id="srv2",
            name="srv2",
            registry_source="srcA",
            url="http://example.com/2",
            risk_tier="medium",
            verdict="ok",
            last_seen=now - timedelta(hours=5),
            last_scanned=now - timedelta(hours=5),
            first_seen=now - timedelta(days=9),
            scan_count=1,
        ),
        # 2 days ago (1-7d) – stale, source srcA
        McpServerRegistry(
            server_id="srv3",
            name="srv3",
            registry_source="srcA",
            url="http://example.com/3",
            risk_tier="high",
            verdict="ok",
            last_seen=now - timedelta(days=2),
            last_scanned=now - timedelta(days=2),
            first_seen=now - timedelta(days=8),
            scan_count=1,
        ),
        # 10 days ago (>7d) – stale, source srcB
        McpServerRegistry(
            server_id="srv4",
            name="srv4",
            registry_source="srcB",
            url="http://example.com/4",
            risk_tier="high",
            verdict="ok",
            last_seen=now - timedelta(days=10),
            last_scanned=now - timedelta(days=10),
            first_seen=now - timedelta(days=20),
            scan_count=1,
        ),
        # never seen (NULL)
        McpServerRegistry(
            server_id="srv5",
            name="srv5",
            registry_source="srcB",
            url="http://example.com/5",
            risk_tier="low",
            verdict="ok",
            last_seen=None,
            last_scanned=None,
            first_seen=now - timedelta(days=5),
            scan_count=0,
        ),
    ]

    with SessionLocal() as db:
        db.add_all(test_rows)
        db.commit()

        result = server_last_seen_staleness(db=db, hours=24)

    # Assertions per acceptance criteria.
    assert result["total"] == 5, "total count mismatch"
    bucket_map = {b["bucket"]: b["count"] for b in result["buckets"]}
    assert bucket_map["<1h"] == 1, "<1h bucket mismatch"
    assert bucket_map["1-24h"] == 1, "1-24h bucket mismatch"
    assert bucket_map["1-7d"] == 1, "1-7d bucket mismatch"
    assert bucket_map[">7d"] == 1, ">7d bucket mismatch"
    assert bucket_map["never"] == 1, "never bucket mismatch"

    stale_map = {s["registry_source"]: s["count"] for s in result["stale_by_source"]}
    assert stale_map.get("srcA", 0) == 1, "stale count for srcA mismatch"
    assert stale_map.get("srcB", 0) == 1, "stale count for srcB mismatch"

    print("PASS")