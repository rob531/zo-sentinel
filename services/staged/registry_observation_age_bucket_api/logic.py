"""logic.py -- data/computation for the registry_observation_age_bucket_api service.

Provides a pure function that operates over a SQLAlchemy Session. The FastAPI
router can depend on ``app.db.get_session`` and call this function directly.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def _bucket_for_age(delta: timedelta) -> str:
    """Return the bucket label for a given age delta."""
    if delta < timedelta(hours=24):
        return "<24h"
    if delta < timedelta(days=7):
        return "1-7d"
    if delta < timedelta(days=30):
        return "7-30d"
    if delta < timedelta(days=90):
        return "30-90d"
    return ">90d"


def registry_observation_age_buckets(db: Session) -> Dict:
    """
    Compute observation‑age buckets for all servers in ``mcp_server_registry``.

    Returns a dict matching the contract:

    {
        "as_of": "<ISO8601 UTC timestamp>",
        "total": <int>,
        "age_buckets": [
            {"bucket": "<bucket>", "count": <int>},
            ...
        ],
        "by_source": [
            {"registry_source": "<source>", "count": <int>},
            ...
        ],
        "stale_assessment": <int>
    }
    """
    now = datetime.utcnow().replace(tzinfo=timezone.utc)

    # Initialise counters
    bucket_order = ["<24h", "1-7d", "7-30d", "30-90d", ">90d", "null"]
    bucket_counts: Dict[str, int] = {b: 0 for b in bucket_order}
    source_counts: Dict[str, int] = {}
    stale_assessment = 0

    rows = db.execute(
        select(
            McpServerRegistry.last_seen,
            McpServerRegistry.registry_source,
            McpServerRegistry.last_assessed,
        )
    ).all()

    total = len(rows)

    for last_seen, registry_source, last_assessed in rows:
        # Age bucket
        if last_seen is None:
            bucket = "null"
        else:
            # Ensure timezone‑aware comparison
            if last_seen.tzinfo is None:
                last_seen = last_seen.replace(tzinfo=timezone.utc)
            delta = now - last_seen
            bucket = _bucket_for_age(delta)
        bucket_counts[bucket] += 1

        # Source aggregation
        src_key = registry_source or "unknown"
        source_counts[src_key] = source_counts.get(src_key, 0) + 1

        # Stale assessment
        if last_assessed is None:
            stale_assessment += 1
        else:
            if last_assessed.tzinfo is None:
                last_assessed = last_assessed.replace(tzinfo=timezone.utc)
            if now - last_assessed > timedelta(days=30):
                stale_assessment += 1

    age_buckets: List[Dict[str, int]] = [
        {"bucket": b, "count": bucket_counts[b]} for b in bucket_order
    ]

    by_source: List[Dict[str, int]] = [
        {"registry_source": src, "count": cnt} for src, cnt in source_counts.items()
    ]

    return {
        "as_of": now.isoformat(),
        "total": total,
        "age_buckets": age_buckets,
        "by_source": by_source,
        "stale_assessment": stale_assessment,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base, get_session  # type: ignore

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Override the dependency used by the service
    def _override_get_session() -> Session:
        return SessionLocal()

    # Seed data
    now = datetime.utcnow().replace(tzinfo=timezone.utc)
    sess = SessionLocal()
    try:
        sess.add_all(
            [
                McpServerRegistry(
                    server_id="srv1",
                    name="srv1",
                    last_seen=now - timedelta(hours=1),
                    registry_source="srcA",
                    last_assessed=now - timedelta(days=10),
                ),
                McpServerRegistry(
                    server_id="srv2",
                    name="srv2",
                    last_seen=now - timedelta(days=3),
                    registry_source="srcA",
                    last_assessed=now - timedelta(days=40),
                ),
                McpServerRegistry(
                    server_id="srv3",
                    name="srv3",
                    last_seen=now - timedelta(days=40),
                    registry_source="srcB",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="srv4",
                    name="srv4",
                    last_seen=None,
                    registry_source="srcB",
                    last_assessed=now - timedelta(days=5),
                ),
            ]
        )
        sess.commit()

        result = registry_observation_age_buckets(sess)

        assert result["total"] == 4, "total count mismatch"
        # Find the ">90d" bucket count
        bucket_map = {b["bucket"]: b["count"] for b in result["age_buckets"]}
        assert bucket_map[">90d"] == 0, ">90d bucket should be 0"
        assert bucket_map["null"] == 1, "null bucket should be 1"
        print("PASS")
    finally:
        sess.close()