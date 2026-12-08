"""logic.py -- data/computation for the registry_new_server_ingest_api service.

Provides a single pure function that aggregates server registry intake over the
last N days, optionally filtered by a registry source. Mirrors the exemplar
style: imports the real data layer (app.db, app.models) and works with a
SQLAlchemy Session. The __main__ block runs a self‑test using an in‑memory
SQLite database with the same schema.
"""
from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpServerRegistry
from app.db import get_session, Base  # get_session for type hinting; Base for test setup


def get_registry_new_server_stats(
    db: Session,
    days: int,
    source: Optional[str] = None,
) -> Dict:
    """Return intake statistics for the last *days* days.

    The result matches the contract expected by the router:

    {
        "generated_at": "<ISO8601 UTC timestamp>",
        "days": <int>,
        "source": <str | None>,
        "days_series": [
            {
                "date": "<YYYY-MM-DD>",
                "count": <int>,
                "never_scanned": <int>,
                "sources": { "<registry_source>": <int>, ... }
            },
            ...
        ],
        "by_source": [
            {"registry_source": "<source>", "count": <int>},
            ...
        ],
        "total": <int>
    }
    """
    # Determine the earliest date to include (inclusive)
    today: date = datetime.utcnow().date()
    start_date: date = today - timedelta(days=days - 1)

    # Base query with optional source filter
    stmt = select(McpServerRegistry).where(
        McpServerRegistry.first_seen >= start_date
    )
    if source is not None:
        stmt = stmt.where(McpServerRegistry.registry_source == source)

    rows: List[McpServerRegistry] = db.scalars(stmt).all()

    # Aggregate per‑day data
    day_map: Dict[date, Dict] = {}
    source_totals: Dict[Optional[str], int] = {}

    for row in rows:
        row_date: date = (
            row.first_seen.date()
            if isinstance(row.first_seen, datetime)
            else row.first_seen
        )
        day_entry = day_map.setdefault(
            row_date,
            {
                "date": row_date.isoformat(),
                "count": 0,
                "never_scanned": 0,
                "sources": {},
            },
        )
        day_entry["count"] += 1
        if getattr(row, "scan_count", 0) == 0:
            day_entry["never_scanned"] += 1

        src = row.registry_source
        day_entry["sources"][src] = day_entry["sources"].get(src, 0) + 1
        source_totals[src] = source_totals.get(src, 0) + 1

    # Build ordered series (oldest → newest)
    days_series = [day_map[d] for d in sorted(day_map)]

    # Build by_source list
    by_source = [
        {"registry_source": src, "count": cnt}
        for src, cnt in sorted(source_totals.items(), key=lambda i: i[0] or "")
    ]

    total = sum(entry["count"] for entry in days_series)

    return {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "days": days,
        "source": source,
        "days_series": days_series,
        "by_source": by_source,
        "total": total,
    }


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite engine compatible with the app's Base metadata
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Dependency override for the test
    def _override_get_session() -> Session:
        with SessionLocal() as sess:
            yield sess

    # Seed data: 4 rows across 2 days and 2 sources
    today_dt = datetime.utcnow()
    day0 = today_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    day1 = day0 - timedelta(days=1)

    seed_rows = [
        McpServerRegistry(
            server_id="s1",
            name="Server One",
            registry_source="SRC_A",
            first_seen=day0,
            last_seen=day0,
            scan_count=0,
        ),
        McpServerRegistry(
            server_id="s2",
            name="Server Two",
            registry_source="SRC_A",
            first_seen=day0,
            last_seen=day0,
            scan_count=3,
        ),
        McpServerRegistry(
            server_id="s3",
            name="Server Three",
            registry_source="SRC_B",
            first_seen=day1,
            last_seen=day1,
            scan_count=0,
        ),
        McpServerRegistry(
            server_id="s4",
            name="Server Four",
            registry_source="SRC_B",
            first_seen=day1,
            last_seen=day1,
            scan_count=2,
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seed_rows)
        session.commit()

        # Run the function under test
        result = get_registry_new_server_stats(session, days=2, source=None)

        # Basic assertions per contract
        assert result["days"] == 2
        assert result["source"] is None
        assert result["total"] == 4
        # Expect two day entries
        assert len(result["days_series"]) == 2

        # Find today's entry
        today_entry = next(
            d for d in result["days_series"] if d["date"] == day0.date().isoformat()
        )
        assert today_entry["count"] == 2
        assert today_entry["never_scanned"] == 1  # only s1

        # Sources summary must contain both sources
        src_names = {s["registry_source"] for s in result["by_source"]}
        assert src_names == {"SRC_A", "SRC_B"}

        print("PASS")