"""logic.py -- data/computation for listing_lane_source_matrix_api.

Provides a single pure function that queries the real McpListingHistory table
and returns a cross‑tabulation of lane vs registry_source counts, together
with the distinct lane and source values observed.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def lane_source_matrix(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Return a matrix of listings per (lane, registry_source).

    The result shape matches the contract expected by the router:
        {
            "matrix": [
                {"lane": <lane>, "registry_source": <source>, "listings": <int>},
                ...
            ],
            "lanes": [<lane>, ...],
            "sources": [<source>, ...],
        }
    """
    rows = db.execute(
        select(
            McpListingHistory.lane,
            McpListingHistory.registry_source,
            func.count(),
        ).group_by(
            McpListingHistory.lane,
            McpListingHistory.registry_source,
        )
    ).all()

    matrix = [
        {
            "lane": lane,
            "registry_source": source,
            "listings": int(cnt),
        }
        for lane, source, cnt in rows
    ]

    lanes = sorted({lane for lane, _, _ in rows if lane is not None})
    sources = sorted({source for _, source, _ in rows if source is not None})

    return {"matrix": matrix, "lanes": lanes, "sources": sources}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Import the declarative base used by the real models so we can create the
    # tables in the in‑memory SQLite database.
    from app.db import Base  # type: ignore

    # In‑memory SQLite engine – compatible with the FastAPI dependency override
    # pattern used in the test harness.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Seed five rows spanning two lanes and two sources.
    with SessionLocal() as session:
        rows = [
            McpListingHistory(
                id=1,
                listing_sha256="sha256-1",
                server_id=1,
                lane="lane-A",
                registry_source="source-X",
            ),
            McpListingHistory(
                id=2,
                listing_sha256="sha256-2",
                server_id=1,
                lane="lane-A",
                registry_source="source-X",
            ),
            McpListingHistory(
                id=3,
                listing_sha256="sha256-3",
                server_id=1,
                lane="lane-A",
                registry_source="source-Y",
            ),
            McpListingHistory(
                id=4,
                listing_sha256="sha256-4",
                server_id=1,
                lane="lane-B",
                registry_source="source-X",
            ),
            McpListingHistory(
                id=5,
                listing_sha256="sha256-5",
                server_id=1,
                lane="lane-B",
                registry_source="source-Y",
            ),
        ]
        session.add_all(rows)
        session.commit()

        result = lane_source_matrix(session)

        # Assertions per the acceptance criteria.
        total_listings = sum(item["listings"] for item in result["matrix"])
        assert total_listings == 5, f"expected 5 listings, got {total_listings}"
        assert len(result["lanes"]) == 2, f"expected 2 lanes, got {len(result['lanes'])}"
        assert (
            len(result["sources"]) == 2
        ), f"expected 2 sources, got {len(result['sources'])}"

        print("PASS")