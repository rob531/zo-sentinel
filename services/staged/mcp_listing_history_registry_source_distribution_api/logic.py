"""logic.py -- data/computation layer for the
mcp_listing_history_registry_source_distribution_api service.

Provides a pure function that aggregates observed `registry_source` values
per `lane` from the real `mcp_listing_history` table.  The function operates
over a SQLAlchemy Session obtained from the real application DB layer
(`app.db.get_session`).  No writes are performed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional, Dict, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def registry_source_distribution(
    db: Session, lane: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Return a list describing, for each lane, the count of rows observed per
    ``registry_source``.

    Parameters
    ----------
    db:
        Active SQLAlchemy Session.
    lane:
        Optional filter – if supplied only rows belonging to this lane are
        considered.

    Returns
    -------
    List[Dict]:
        ``[{"lane": "<lane>", "sources": [{"registry_source": "<src>", "count": n}, …]}, …]``
    """
    stmt = (
        select(
            McpListingHistory.lane,
            McpListingHistory.registry_source,
            func.count(),
        )
        .group_by(McpListingHistory.lane, McpListingHistory.registry_source)
    )
    if lane is not None:
        stmt = stmt.where(McpListingHistory.lane == lane)

    rows = db.execute(stmt).all()

    # Aggregate into the required nested structure.
    agg: Dict[str, List[Dict[str, Any]]] = {}
    for lane_val, src_val, cnt in rows:
        lane_key = lane_val or "unknown"
        src_key = src_val or "unknown"
        agg.setdefault(lane_key, []).append(
            {"registry_source": src_key, "count": int(cnt)}
        )

    return [{"lane": l, "sources": s} for l, s in agg.items()]


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The contract test builds an in‑memory SQLite DB, seeds it with four rows
    # spanning two lanes and three distinct registry_source values, then
    # exercises the function directly.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base  # declarative base used by the real models

    # ------------------------------------------------------------------- #
    # Setup in‑memory DB and create the required tables.
    # ------------------------------------------------------------------- #
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, future=True)
    db = SessionLocal()

    # ------------------------------------------------------------------- #
    # Seed data – four rows, two lanes, three sources.
    # ------------------------------------------------------------------- #
    rows = [
        McpListingHistory(
            lane="lane_a",
            registry_source="source_x",
            server_id=1,
            listing_sha256="sha1",
        ),
        McpListingHistory(
            lane="lane_a",
            registry_source="source_y",
            server_id=2,
            listing_sha256="sha2",
        ),
        McpListingHistory(
            lane="lane_b",
            registry_source="source_x",
            server_id=3,
            listing_sha256="sha3",
        ),
        McpListingHistory(
            lane="lane_b",
            registry_source="source_z",
            server_id=4,
            listing_sha256="sha4",
        ),
    ]
    db.add_all(rows)
    db.commit()

    # ------------------------------------------------------------------- #
    # Execute the aggregation.
    # ------------------------------------------------------------------- #
    result = registry_source_distribution(db)

    # ------------------------------------------------------------------- #
    # Validate expectations.
    # ------------------------------------------------------------------- #
    total_counts = sum(
        src["count"] for lane_dict in result for src in lane_dict["sources"]
    )
    assert len(result) == 2, "expected two distinct lanes"
    assert total_counts == 4, "expected total count of four rows"

    # ------------------------------------------------------------------- #
    # Success indicator.
    # ------------------------------------------------------------------- #
    print("PASS")