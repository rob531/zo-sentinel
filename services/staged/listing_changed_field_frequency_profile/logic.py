"""logic.py -- data/computation for the listing_changed_field_frequency_profile service.

Provides a single pure function that operates over a SQLAlchemy Session
connected to the real app database (app.db). The function aggregates the
mcp_listing_history table to report how often each listing field changes,
along with lane and registry_source breakdowns.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_changed_field_frequency_profile(db: Session) -> Dict:
    """Compute change‑frequency statistics for listing history.

    Returns a mapping with:
        generated_at: ISO‑8601 UTC timestamp,
        total_rows: total history rows,
        distinct_servers: distinct server_id count,
        distinct_sha256: distinct listing_sha256 count,
        duplicate_ratio: (total_rows - distinct_sha256) / total_rows,
        by_field: list of {field, count, share_of_changes},
        by_lane: list of {lane, rows, distinct_servers},
        by_registry_source: list of {registry_source, rows, distinct_servers}.
    """
    # ----- overall counts -------------------------------------------------
    total_rows: int = db.scalar(select(func.count()).select_from(McpListingHistory))
    distinct_servers: int = db.scalar(
        select(func.count(func.distinct(McpListingHistory.server_id)))
    )
    distinct_sha256: int = db.scalar(
        select(func.count(func.distinct(McpListingHistory.listing_sha256)))
    )
    duplicate_ratio: float = (
        (total_rows - distinct_sha256) / total_rows if total_rows else 0.0
    )

    # ----- lane breakdown -------------------------------------------------
    lane_rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count(),
            func.count(func.distinct(McpListingHistory.server_id)),
        ).group_by(McpListingHistory.lane)
    ).all()
    by_lane: List[Dict] = [
        {
            "lane": lane,
            "rows": int(rows),
            "distinct_servers": int(distinct_srv),
        }
        for lane, rows, distinct_srv in lane_rows
    ]

    # ----- registry_source breakdown ---------------------------------------
    src_rows = db.execute(
        select(
            McpListingHistory.registry_source,
            func.count(),
            func.count(func.distinct(McpListingHistory.server_id)),
        ).group_by(McpListingHistory.registry_source)
    ).all()
    by_registry_source: List[Dict] = [
        {
            "registry_source": src,
            "rows": int(rows),
            "distinct_servers": int(distinct_srv),
        }
        for src, rows, distinct_srv in src_rows
    ]

    # ----- field frequency ------------------------------------------------
    changed_vals = db.scalars(select(McpListingHistory.changed_fields)).all()
    field_counts: Dict[str, int] = {}
    total_changes = 0
    for val in changed_vals:
        if not val:
            continue
        parts = [p.strip() for p in val.split(",") if p.strip()]
        for p in parts:
            field_counts[p] = field_counts.get(p, 0) + 1
            total_changes += 1

    by_field: List[Dict] = [
        {
            "field": field,
            "count": cnt,
            "share_of_changes": cnt / total_changes if total_changes else 0.0,
        }
        for field, cnt in field_counts.items()
    ]
    by_field.sort(key=lambda x: x["count"], reverse=True)

    # ----- assemble result -------------------------------------------------
    result = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "total_rows": total_rows,
        "distinct_servers": distinct_servers,
        "distinct_sha256": distinct_sha256,
        "duplicate_ratio": duplicate_ratio,
        "by_field": by_field,
        "by_lane": by_lane,
        "by_registry_source": by_registry_source,
    }
    return result


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Self‑test using an in‑memory SQLite DB.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base

    # Build an isolated engine and session.
    engine = create_engine("sqlite:///:memory:", future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Create tables.
    Base.metadata.create_all(engine)

    # Seed data.
    sess = SessionLocal()
    rows = [
        McpListingHistory(
            id=1,
            server_id=1,
            listing_sha256="sha1",
            name="first",
            changed_fields="name,description",
            lane="prod",
            registry_source="srcA",
            url="http://example.com/1",
            description="desc1",
        ),
        McpListingHistory(
            id=2,
            server_id=2,
            listing_sha256="sha1",  # duplicate sha256
            name="second",
            changed_fields="url",
            lane="dev",
            registry_source="srcB",
            url="http://example.com/2",
            description="desc2",
        ),
        McpListingHistory(
            id=3,
            server_id=1,
            listing_sha256="sha2",
            name="third",
            changed_fields="name",
            lane="prod",
            registry_source="srcA",
            url="http://example.com/3",
            description="desc3",
        ),
    ]
    sess.add_all(rows)
    sess.commit()

    # Run the computation.
    out = listing_changed_field_frequency_profile(sess)

    # Assertions per contract.
    assert out["total_rows"] == 3, "total_rows mismatch"
    assert out["duplicate_ratio"] > 0, "duplicate_ratio should be > 0"
    name_entry = next((f for f in out["by_field"] if f["field"] == "name"), None)
    assert name_entry is not None, "'name' field missing"
    assert name_entry["count"] == 2, "expected count for 'name' is 2"

    print("PASS")