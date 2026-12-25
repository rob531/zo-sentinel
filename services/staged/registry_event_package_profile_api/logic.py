"""logic.py -- data/computation layer for the registry_event_package_profile_api service.

Provides a single pure function that operates over a SQLAlchemy Session.
The router (services/staged/registry_event_package_profile_api/router.py)
injects the session via Depends(get_session) and returns the result as a
Pydantic model.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


def profile_registry_event_packages(
    db: Session,
    ecosystem: Optional[str] = None,
    limit: int = 25,
) -> Dict[str, Any]:
    """Return a supply‑chain view of registry publication events.

    The result shape is::

        {
            "total_events": int,
            "distinct_packages": int,
            "distinct_servers": int,
            "by_package": [
                {
                    "package": str,
                    "ecosystem": str,
                    "event_count": int,
                    "server_count": int,
                    "last_published": str,   # ISO‑8601 timestamp
                },
                ...
            ],
        }

    * ``ecosystem`` – optional filter on the event ecosystem.
    * ``limit`` – maximum number of package rows returned (default 25).

    Null package or ecosystem values are rendered as ``"unknown"``.
    """
    # ------------------------------------------------------------------ #
    # Base filter (optional ecosystem restriction)
    # ------------------------------------------------------------------ #
    base_filter = []
    if ecosystem is not None:
        base_filter.append(McpRegistryEvent.ecosystem == ecosystem)

    # ------------------------------------------------------------------ #
    # Aggregate totals
    # ------------------------------------------------------------------ #
    total_events_q = select(func.count()).select_from(McpRegistryEvent)
    distinct_packages_q = select(
        func.count(func.distinct(func.coalesce(McpRegistryEvent.package, "unknown")))
    )
    distinct_servers_q = select(
        func.count(func.distinct(func.coalesce(McpRegistryEvent.server_id, "unknown")))
    )
    if base_filter:
        total_events_q = total_events_q.where(*base_filter)
        distinct_packages_q = distinct_packages_q.where(*base_filter)
        distinct_servers_q = distinct_servers_q.where(*base_filter)

    total_events = db.execute(total_events_q).scalar_one()
    distinct_packages = db.execute(distinct_packages_q).scalar_one()
    distinct_servers = db.execute(distinct_servers_q).scalar_one()

    # ------------------------------------------------------------------ #
    # Per‑package aggregation
    # ------------------------------------------------------------------ #
    pkg_q = (
        select(
            func.coalesce(McpRegistryEvent.package, "unknown").label("package"),
            func.coalesce(McpRegistryEvent.ecosystem, "unknown").label("ecosystem"),
            func.count().label("event_count"),
            func.count(func.distinct(func.coalesce(McpRegistryEvent.server_id, "unknown"))).label(
                "server_count"
            ),
            func.max(McpRegistryEvent.published_at).label("last_published"),
        )
        .where(*base_filter)
        .group_by(McpRegistryEvent.package, McpRegistryEvent.ecosystem)
        .order_by(desc("event_count"))
        .limit(limit)
    )

    rows = db.execute(pkg_q).all()

    by_package: List[Dict[str, Any]] = []
    for row in rows:
        pkg, eco, ev_cnt, srv_cnt, last_pub = row
        if isinstance(last_pub, datetime):
            last_pub_str = last_pub.isoformat()
        else:
            last_pub_str = None
        by_package.append(
            {
                "package": pkg,
                "ecosystem": eco,
                "event_count": int(ev_cnt),
                "server_count": int(srv_cnt),
                "last_published": last_pub_str,
            }
        )

    return {
        "total_events": int(total_events),
        "distinct_packages": int(distinct_packages),
        "distinct_servers": int(distinct_servers),
        "by_package": by_package,
    }


# ---------------------------------------------------------------------- #
# Self‑test executed when the module is run directly.
# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime, timezone, timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base to create tables in the in‑memory DB.
    from app.db import Base

    # In‑memory SQLite engine – isolated for the test.
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed data: three events across two packages.
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)
        ev1 = McpRegistryEvent(
            id=1,
            ecosystem="npm",
            package="pkgA",
            server_id="srv1",
            registry_name="npmjs",
            version="1.0.0",
            published_at=now - timedelta(days=2),
            observed_at=now - timedelta(days=2, minutes=5),
        )
        ev2 = McpRegistryEvent(
            id=2,
            ecosystem="npm",
            package="pkgA",
            server_id="srv2",
            registry_name="npmjs",
            version="1.1.0",
            published_at=now - timedelta(days=1),
            observed_at=now - timedelta(days=1, minutes=3),
        )
        ev3 = McpRegistryEvent(
            id=3,
            ecosystem="pypi",
            package="pkgB",
            server_id="srv1",
            registry_name="pypi",
            version="0.5.0",
            published_at=now - timedelta(hours=12),
            observed_at=now - timedelta(hours=12, minutes=2),
        )
        db.add_all([ev1, ev2, ev3])
        db.commit()

        result = profile_registry_event_packages(db)

        assert result["total_events"] == 3, "total_events mismatch"
        assert result["distinct_packages"] == 2, "distinct_packages mismatch"

        # Find the entry for pkgA (should have event_count == 2)
        pkg_a_entry = next(
            (item for item in result["by_package"] if item["package"] == "pkgA"), None
        )
        assert pkg_a_entry is not None, "pkgA entry missing"
        assert pkg_a_entry["event_count"] == 2, "pkgA event_count mismatch"

        print("PASS")