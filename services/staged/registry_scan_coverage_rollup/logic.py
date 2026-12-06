"""logic.py -- data/computation layer for registry_scan_coverage_rollup service.

Provides a pure function that aggregates scan coverage statistics per
registry_source from the real McpServerRegistry table.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, List

from sqlalchemy import case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def registry_scan_coverage(db: Session) -> Dict[str, Any]:
    """Compute scan‑coverage roll‑up per registry_source.

    Returns a mapping with a generation timestamp and a list of source‑level
    statistics:
        {
            "generated_at": "<ISO‑timestamp>",
            "sources": [
                {
                    "registry_source": str,
                    "total_servers": int,
                    "ever_scanned": int,
                    "never_scanned": int,
                    "stale_scanned": int,
                    "stale_seen": int,
                    "coverage_pct": float,
                },
                ...
            ],
        }
    """
    now = datetime.datetime.utcnow()
    stale_scanned_cutoff = now - datetime.timedelta(days=30)
    stale_seen_cutoff = now - datetime.timedelta(days=7)

    # Conditional aggregates
    ever_scanned_case = case((McpServerRegistry.scan_count > 0, 1), else_=0)
    never_scanned_case = case((McpServerRegistry.scan_count == 0, 1), else_=0)
    stale_scanned_case = case(
        (
            McpServerRegistry.last_scanned != None,
            case((McpServerRegistry.last_scanned < stale_scanned_cutoff, 1), else_=0),
        ),
        else_=0,
    )
    stale_seen_case = case(
        (
            McpServerRegistry.last_seen != None,
            case((McpServerRegistry.last_seen < stale_seen_cutoff, 1), else_=0),
        ),
        else_=0,
    )

    stmt = (
        select(
            McpServerRegistry.registry_source.label("registry_source"),
            func.count().label("total_servers"),
            func.sum(ever_scanned_case).label("ever_scanned"),
            func.sum(never_scanned_case).label("never_scanned"),
            func.sum(stale_scanned_case).label("stale_scanned"),
            func.sum(stale_seen_case).label("stale_seen"),
        )
        .group_by(McpServerRegistry.registry_source)
    )

    rows = db.execute(stmt).all()

    sources: List[Dict[str, Any]] = []
    for (
        registry_source,
        total_servers,
        ever_scanned,
        never_scanned,
        stale_scanned,
        stale_seen,
    ) in rows:
        total = int(total_servers)
        ever = int(ever_scanned)
        coverage = round(ever / total, 3) if total else 0.0
        sources.append(
            {
                "registry_source": registry_source,
                "total_servers": total,
                "ever_scanned": ever,
                "never_scanned": int(never_scanned),
                "stale_scanned": int(stale_scanned),
                "stale_seen": int(stale_seen),
                "coverage_pct": coverage,
            }
        )

    return {"generated_at": now.isoformat(), "sources": sources}


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:", future=True, echo=False)
    # Create tables based on the real metadata
    from app.db import Base  # type: ignore

    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    now = datetime.datetime.utcnow()
    with SessionLocal() as session:
        # Seed four servers across two sources
        servers = [
            McpServerRegistry(
                server_id="s1",
                name="Server 1",
                registry_source="sourceA",
                scan_count=1,
                last_scanned=now - datetime.timedelta(days=1),
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="s2",
                name="Server 2",
                registry_source="sourceA",
                scan_count=0,
                last_scanned=None,
                last_seen=now,
            ),
            McpServerRegistry(
                server_id="s3",
                name="Server 3",
                registry_source="sourceB",
                scan_count=1,
                last_scanned=now - datetime.timedelta(days=90),
                last_seen=now - datetime.timedelta(days=8),
            ),
            McpServerRegistry(
                server_id="s4",
                name="Server 4",
                registry_source="sourceB",
                scan_count=1,
                last_scanned=now - datetime.timedelta(days=1),
                last_seen=now,
            ),
        ]
        session.add_all(servers)
        session.commit()

        result = registry_scan_coverage(session)

        # Basic contract assertions
        assert isinstance(result, dict)
        sources = result.get("sources")
        assert isinstance(sources, list) and len(sources) == 2

        # Locate sourceA entry
        src_a = next(s for s in sources if s["registry_source"] == "sourceA")
        assert src_a["total_servers"] == 2
        assert src_a["never_scanned"] >= 1
        assert src_a["coverage_pct"] == 0.5

        print("PASS")