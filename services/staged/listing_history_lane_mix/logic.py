"""logic.py -- data/computation for the listing_history_lane_mix service.

Provides a pure function that aggregates rows from the real
`mcp_listing_history` table (model :class:`app.models.McpListingHistory`),
grouped by the ``lane`` column. The router layer can import this function
and expose the result via the API contract.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def lane_mix_histogram(db: Session) -> List[Dict[str, Any]]:
    """Return lane‑wise counts and first/last observation timestamps.

    The query is a pure read‑only SELECT that groups by ``lane`` and
    aggregates:

    * ``count`` – number of rows in the lane
    * ``first_observed_at`` – earliest ``observed_at`` timestamp
    * ``last_observed_at`` – latest ``observed_at`` timestamp

    The result is a list of dictionaries, each containing the keys
    ``lane``, ``count``, ``first_observed_at`` and ``last_observed_at``.
    """
    rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count().label("cnt"),
            func.min(McpListingHistory.observed_at).label("first_observed_at"),
            func.max(McpListingHistory.observed_at).label("last_observed_at"),
        )
        .group_by(McpListingHistory.lane)
    ).all()

    out: List[Dict[str, Any]] = []
    for lane, cnt, first, last in rows:
        out.append(
            {
                "lane": lane,
                "count": int(cnt),
                "first_observed_at": first,
                "last_observed_at": last,
            }
        )
    return out


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # In‑memory SQLite for the self‑test – creates only the table we need.
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Create the table schema for McpListingHistory in the temporary DB.
    McpListingHistory.__table__.create(bind=engine)

    # Seed data: 4 rows across 2 lanes, lane "alpha" has 3 rows.
    seed_data = [
        McpListingHistory(
            id=1,
            server_id=10,
            listing_sha256="sha256-1",
            name="pkg1",
            registry_source="src",
            url="http://example.com/1",
            description="desc1",
            changed_fields="field1",
            lane="alpha",
            observed_at=datetime(2023, 1, 1, 12, 0, 0),
        ),
        McpListingHistory(
            id=2,
            server_id=11,
            listing_sha256="sha256-2",
            name="pkg2",
            registry_source="src",
            url="http://example.com/2",
            description="desc2",
            changed_fields="field2",
            lane="alpha",
            observed_at=datetime(2023, 1, 2, 13, 0, 0),
        ),
        McpListingHistory(
            id=3,
            server_id=12,
            listing_sha256="sha256-3",
            name="pkg3",
            registry_source="src",
            url="http://example.com/3",
            description="desc3",
            changed_fields="field3",
            lane="alpha",
            observed_at=datetime(2023, 1, 3, 14, 0, 0),
        ),
        McpListingHistory(
            id=4,
            server_id=13,
            listing_sha256="sha256-4",
            name="pkg4",
            registry_source="src",
            url="http://example.com/4",
            description="desc4",
            changed_fields="field4",
            lane="beta",
            observed_at=datetime(2023, 1, 4, 15, 0, 0),
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seed_data)
        session.commit()

        result = lane_mix_histogram(session)

        # Verify contract expectations.
        total_count = sum(item["count"] for item in result)
        assert total_count == 4, f"expected total 4, got {total_count}"

        alpha_entry = next((i for i in result if i["lane"] == "alpha"), None)
        assert alpha_entry is not None, "alpha lane missing"
        assert alpha_entry["count"] == 3, f"alpha count expected 3, got {alpha_entry['count']}"

    print("PASS")