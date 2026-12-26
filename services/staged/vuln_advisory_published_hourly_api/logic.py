"""logic.py -- data/computation for vuln_advisory_published_hourly_api.

Provides a read‑only aggregation of VulnAdvisory publish times by hour of day
over a configurable recent window.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def advisory_hourly_stats(db: Session, days: int = 30) -> Dict:
    """Return hourly publish‑time statistics for the last *days* VulnAdvisories.

    The *days* argument is clamped to the inclusive range 1‑365.  The result
    contains:

    - ``days`` – the effective window size,
    - ``hour_of_day`` – a list of 24 dicts ``{'hour': int, 'count': int}``,
    - ``total_advisories`` – total rows in the window,
    - ``oldest_published_at`` / ``newest_published_at`` – ISO‑8601 timestamps
      (or ``None`` if no rows).

    All computation is performed read‑only via the supplied SQLAlchemy
    ``Session``.
    """
    # Clamp days to allowed range.
    days = max(1, min(days, 365))

    cutoff = datetime.utcnow() - timedelta(days=days)

    # Pull the timestamps of rows that fall inside the window.
    timestamps: List[datetime] = db.execute(
        select(VulnAdvisory.published_at).where(VulnAdvisory.published_at >= cutoff)
    ).scalars().all()

    # Bucket by hour of day.
    hour_counts = [0] * 24
    for ts in timestamps:
        hour_counts[ts.hour] += 1

    total = len(timestamps)
    oldest = min(timestamps) if timestamps else None
    newest = max(timestamps) if timestamps else None

    return {
        "days": days,
        "hour_of_day": [{"hour": h, "count": hour_counts[h]} for h in range(24)],
        "total_advisories": total,
        "oldest_published_at": oldest.isoformat() if oldest else None,
        "newest_published_at": newest.isoformat() if newest else None,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Build an in‑memory SQLite DB and create the needed table(s).
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Create tables for the models we touch.
    VulnAdvisory.__table__.metadata.create_all(engine)

    # Dependency override for the test FastAPI app.
    test_app = FastAPI()

    def get_test_session() -> Session:
        return SessionLocal()

    test_app.dependency_overrides[get_session] = get_test_session

    # Seed data.
    now = datetime.utcnow()
    with SessionLocal() as sess:
        # Row 1 – hour 09
        sess.add(
            VulnAdvisory(
                id="1",
                feed="test",
                severity="low",
                ecosystem="pypi",
                package="pkg1",
                published_at=now - timedelta(days=1, hours=now.hour - 9, minutes=now.minute, seconds=now.second, microseconds=now.microsecond),
                fetched_at=now,
                source_url="https://example.com/1",
            )
        )
        # Row 2 – hour 12 (exact)
        sess.add(
            VulnAdvisory(
                id="2",
                feed="test",
                severity="medium",
                ecosystem="npm",
                package="pkg2",
                published_at=now - timedelta(days=2, hours=now.hour - 12, minutes=now.minute, seconds=now.second, microseconds=now.microsecond),
                fetched_at=now,
                source_url="https://example.com/2",
            )
        )
        # Row 3 – hour 12 (30 min later)
        sess.add(
            VulnAdvisory(
                id="3",
                feed="test",
                severity="high",
                ecosystem="rubygems",
                package="pkg3",
                published_at=now - timedelta(days=3, hours=now.hour - 12, minutes=30, seconds=now.second, microseconds=now.microsecond),
                fetched_at=now,
                source_url="https://example.com/3",
            )
        )
        # Row 4 – far older, should be excluded.
        sess.add(
            VulnAdvisory(
                id="4",
                feed="test",
                severity="low",
                ecosystem="pypi",
                package="oldpkg",
                published_at=now - timedelta(days=400),
                fetched_at=now,
                source_url="https://example.com/old",
            )
        )
        sess.commit()

    # Run the logic.
    with SessionLocal() as db:
        result = advisory_hourly_stats(db, days=30)

    # Assertions per acceptance criteria.
    assert result["total_advisories"] == 3, "total_advisories mismatch"
    assert len(result["hour_of_day"]) == 24, "hour_of_day length mismatch"
    hour_counts = {h["hour"]: h["count"] for h in result["hour_of_day"]}
    assert hour_counts[12] == 2, "12‑hour count mismatch"
    assert hour_counts[9] == 1, "9‑hour count mismatch"
    for h in range(24):
        if h not in (9, 12):
            assert hour_counts[h] == 0, f"unexpected count at hour {h}"

    print("PASS")