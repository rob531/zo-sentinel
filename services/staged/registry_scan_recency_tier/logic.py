"""logic.py -- data/computation for the registry_scan_recency_tier service.

Provides a single pure function that operates over a SQLAlchemy Session
and returns the bucketed scan‑recency statistics required by the router.
"""
from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def registry_scan_recency_tier(db: Session) -> Dict:
    """
    Return scan‑recency buckets for all servers in the registry.

    The result shape matches the router contract:
    {
        "buckets": [
            {
                "bucket": <bucket_name>,
                "count": <int>,
                "by_tier": {<risk_tier>: <int>, ...}
            },
            ...
        ],
        "total": <int>,
        "never_scored_servers": [
            {"server_id": <str>, "name": <str>, "risk_tier": <str>},
            ...
        ],
    }
    """
    now = datetime.datetime.utcnow()

    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_scanned,
        )
    ).all()

    # bucket -> total count
    bucket_counts: Dict[str, int] = defaultdict(int)
    # bucket -> risk_tier -> count
    bucket_by_tier: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    never_scored: List[Dict] = []

    for server_id, name, risk_tier, last_scanned in rows:
        tier_key = risk_tier or "unknown"

        if last_scanned is None:
            bucket = "never_scanned"
            never_scored.append(
                {"server_id": server_id, "name": name, "risk_tier": tier_key}
            )
        else:
            delta = now - last_scanned
            if delta <= datetime.timedelta(hours=24):
                bucket = "scanned_24h"
            elif delta <= datetime.timedelta(days=7):
                bucket = "scanned_7d"
            elif delta <= datetime.timedelta(days=30):
                bucket = "scanned_30d"
            else:
                bucket = "stale_30d_plus"

        bucket_counts[bucket] += 1
        bucket_by_tier[bucket][tier_key] += 1

    # Build bucket list preserving a deterministic order
    bucket_order = [
        "never_scanned",
        "scanned_24h",
        "scanned_7d",
        "scanned_30d",
        "stale_30d_plus",
    ]
    buckets_list = []
    for b in bucket_order:
        if b in bucket_counts:
            buckets_list.append(
                {
                    "bucket": b,
                    "count": bucket_counts[b],
                    "by_tier": dict(bucket_by_tier[b]),
                }
            )

    result = {
        "buckets": buckets_list,
        "total": len(rows),
        "never_scored_servers": never_scored[:50],
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import Base from the app's db module – it is the declarative base used by
    # all model classes.
    from app.db import Base  # type: ignore

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    now = datetime.datetime.utcnow()
    test_rows = [
        # never scanned
        McpServerRegistry(
            server_id="srv-0",
            name="NeverScanned",
            risk_tier="low",
            last_scanned=None,
            last_seen=now,
            registry_source="test",
        ),
        # scanned within 24h
        McpServerRegistry(
            server_id="srv-1",
            name="Recent",
            risk_tier="medium",
            last_scanned=now - datetime.timedelta(hours=1),
            last_seen=now,
            registry_source="test",
        ),
        # scanned between 7d and 30d (mid)
        McpServerRegistry(
            server_id="srv-2",
            name="Mid",
            risk_tier="high",
            last_scanned=now - datetime.timedelta(days=10),
            last_seen=now,
            registry_source="test",
        ),
        # scanned >30d (old)
        McpServerRegistry(
            server_id="srv-3",
            name="Old",
            risk_tier="critical",
            last_scanned=now - datetime.timedelta(days=40),
            last_seen=now,
            registry_source="test",
        ),
    ]

    with SessionLocal() as session:
        session.add_all(test_rows)
        session.commit()

        out = registry_scan_recency_tier(session)

        assert out["total"] == 4, "total count mismatch"
        assert len(out["never_scored_servers"]) == 1, "never_scored_servers count mismatch"
        assert out["never_scored_servers"][0]["server_id"] == "srv-0", "wrong never_scored server"

    print("PASS")