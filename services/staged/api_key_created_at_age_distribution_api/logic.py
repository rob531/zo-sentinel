"""logic.py -- data/computation for api_key_created_at_age_distribution_api.

Provides a pure function that operates over a SQLAlchemy Session. The router
layer can import and call :func:`age_distribution` directly, keeping the HTTP
concerns separate from the data logic.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApiKey, Org


def _bucket_for_age(days: int) -> str:
    """Return the bucket label for a given age in days."""
    if days <= 7:
        return "0-7d"
    if days <= 30:
        return "8-30d"
    if days <= 90:
        return "31-90d"
    if days <= 365:
        return "91-365d"
    return ">365d"


def age_distribution(db: Session, days: int) -> Dict:
    """
    Compute the age distribution of API keys.

    Parameters
    ----------
    db:
        Active SQLAlchemy Session.
    days:
        Echoed back in the response; the service does not filter on it.

    Returns
    -------
    dict
        ``{
            "days": int,
            "total_keys": int,
            "bands": [{"band": str, "count": int}, ...],
            "by_org": [{"org_id": int, "count": int}, ...],
        }``

    The function reads *only* the ``api_keys`` table (via :class:`ApiKey`) and
    aggregates counts per age bucket and per organisation.
    """
    now = datetime.now(timezone.utc)

    # Pull the minimal columns required.
    rows = db.execute(
        select(ApiKey.id, ApiKey.org_id, ApiKey.created_at)
    ).all()

    total_keys = len(rows)

    # Counters for buckets and per‑org aggregation.
    band_counter: Counter[str] = Counter()
    org_counter: Counter[int] = Counter()

    for _, org_id, created_at in rows:
        # ``created_at`` may be naive or aware; normalise to UTC.
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        age_days = (now - created_at).days
        band = _bucket_for_age(age_days)
        band_counter[band] += 1
        org_counter[org_id] += 1

    # Build the response structure.
    bands: List[Dict[str, int]] = [
        {"band": band, "count": count}
        for band, count in band_counter.items()
    ]
    by_org: List[Dict[str, int]] = [
        {"org_id": org_id, "count": count}
        for org_id, count in org_counter.items()
    ]

    return {
        "days": days,
        "total_keys": total_keys,
        "bands": bands,
        "by_org": by_org,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite for the self‑test.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Create tables using the real declarative base.
    from app.models import Base  # noqa: E402

    Base.metadata.create_all(engine)

    # Seed test data.
    test_session = SessionLocal()
    org = Org(id=1, name="TestOrg", created_at=datetime.utcnow())
    test_session.add(org)
    test_session.flush()  # obtain org.id if needed

    now = datetime.utcnow().replace(tzinfo=timezone.utc)
    offsets = [1, 10, 45, 400]  # days ago
    for i, offset in enumerate(offsets, start=1):
        key = ApiKey(
            id=i,
            key_hash=f"hash{i}",
            label=f"key{i}",
            org_id=org.id,
            created_at=now - timedelta(days=offset),
        )
        test_session.add(key)

    test_session.commit()

    # Run the logic.
    result = age_distribution(test_session, days=0)

    # Assertions per the acceptance criteria.
    assert result["total_keys"] == 4, "total_keys mismatch"
    band_counts = {b["band"]: b["count"] for b in result["bands"]}
    assert sum(band_counts.values()) == result["total_keys"], "band sum mismatch"
    assert band_counts.get(">365d", 0) == 1, "expected one key >365d"
    print("PASS")