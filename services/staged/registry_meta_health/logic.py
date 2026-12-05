"""logic.py -- data/computation layer for the registry_meta_health service.

Provides a pure function that aggregates health information from the
`mcp_server_registry` table. The function can be exercised directly in tests
or via a FastAPI router (router.py) that simply returns its result.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry


def registry_meta_health(
    db: Session,
    source: Optional[str] = None,
    days: int = 30,
) -> Dict:
    """Return health metrics for the server registry.

    Args:
        db: SQLAlchemy Session.
        source: Optional registry_source filter.
        days: Window size (in days) for the *stale_last_seen* check.

    Returns:
        A dict matching the contract shape.
    """
    # Base query
    stmt = select(McpServerRegistry)
    if source:
        stmt = stmt.where(McpServerRegistry.registry_source == source)

    rows = db.scalars(stmt).all()

    now = datetime.utcnow()

    total_servers = len(rows)
    null_meta_count = sum(1 for r in rows if r.meta is None)
    missing_risk_tier_count = sum(1 for r in rows if not r.risk_tier)
    missing_verdict_count = sum(1 for r in rows if not r.verdict)
    stale_last_seen_count = sum(
        1
        for r in rows
        if r.last_seen and r.last_seen < now - timedelta(days=days)
    )

    # Group by source for per‑source health
    groups: Dict[Optional[str], list[McpServerRegistry]] = defaultdict(list)
    for r in rows:
        groups[r.registry_source].append(r)

    by_source: Dict[str, dict] = {}
    for src, items in groups.items():
        count = len(items)
        src_null_meta = sum(1 for r in items if r.meta is None)
        src_missing_risk = sum(1 for r in items if not r.risk_tier)
        src_missing_verdict = sum(1 for r in items if not r.verdict)

        scan_counts = [r.scan_count for r in items if r.scan_count is not None]
        median_scan_count = 0
        if scan_counts:
            sorted_sc = sorted(scan_counts)
            mid = len(sorted_sc) // 2
            if len(sorted_sc) % 2:
                median_scan_count = sorted_sc[mid]
            else:
                median_scan_count = (sorted_sc[mid - 1] + sorted_sc[mid]) / 2

        by_source[src or "unknown"] = {
            "count": count,
            "null_meta": src_null_meta,
            "missing_risk_tier": src_missing_risk,
            "missing_verdict": src_missing_verdict,
            "median_scan_count": median_scan_count,
        }

    return {
        "total_servers": total_servers,
        "by_source": by_source,
        "null_meta_count": null_meta_count,
        "missing_risk_tier_count": missing_risk_tier_count,
        "missing_verdict_count": missing_verdict_count,
        "stale_last_seen_count": stale_last_seen_count,
        "windows": {"days": days, "checked_at": now.isoformat()},
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite engine (Postgres‑compatible for the used features)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables for the models we use
    McpServerRegistry.__table__.metadata.create_all(engine)

    # Seed data
    now = datetime.utcnow()
    seed = [
        McpServerRegistry(
            server_id="s1",
            name="Server One",
            registry_source="srcA",
            risk_tier="high",
            verdict="good",
            confidence=0.9,
            meta=None,
            scan_count=5,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="s2",
            name="Server Two",
            registry_source="srcA",
            risk_tier=None,
            verdict="bad",
            confidence=0.8,
            meta="{}",
            scan_count=3,
            last_seen=now,
        ),
        McpServerRegistry(
            server_id="s3",
            name="Server Three",
            registry_source="srcB",
            risk_tier="low",
            verdict="good",
            confidence=0.95,
            meta="{}",
            scan_count=7,
            last_seen=now,
        ),
    ]

    with SessionLocal() as sess:
        sess.add_all(seed)
        sess.commit()

        result = registry_meta_health(sess)

    # Assertions per contract
    assert result["total_servers"] == 3, "total_servers mismatch"
    assert result["null_meta_count"] == 1, "null_meta_count mismatch"
    assert result["missing_risk_tier_count"] == 1, "missing_risk_tier_count mismatch"
    assert "srcA" in result["by_source"], "srcA missing in by_source"
    assert "srcB" in result["by_source"], "srcB missing in by_source"

    print("PASS")