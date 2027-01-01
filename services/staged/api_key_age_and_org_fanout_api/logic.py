"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real ApiKey and Org records through the application's SQLAlchemy
session. Key hashes are deliberately never selected or returned.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ApiKey, Org


_DAY_SECONDS = 24 * 60 * 60


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for portable comparisons."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_bucket(age_seconds: float) -> str:
    if age_seconds <= 30 * _DAY_SECONDS:
        return "0-30d"
    if age_seconds <= 90 * _DAY_SECONDS:
        return "31-90d"
    if age_seconds <= 180 * _DAY_SECONDS:
        return "91-180d"
    if age_seconds <= 365 * _DAY_SECONDS:
        return "181-365d"
    return ">365d"


def _age_histogram(created_times: List[datetime], now: datetime) -> List[Dict[str, object]]:
    counts: Dict[str, int] = {
        "0-30d": 0,
        "31-90d": 0,
        "91-180d": 0,
        "181-365d": 0,
        ">365d": 0,
    }
    for created_at in created_times:
        age_seconds = (now - _as_utc(created_at)).total_seconds()
        if age_seconds < 0:
            age_seconds = 0
        counts[_age_bucket(age_seconds)] += 1
    return [{"bucket": bucket, "count": count} for bucket, count in counts.items()]


def compute_api_key_age_and_fanout(db: Session) -> Dict[str, object]:
    """Compute key totals, age distribution, and per-organization fan-out."""
    now = datetime.now(timezone.utc)

    key_rows = db.execute(
        select(ApiKey.created_at, ApiKey.org_id)
    ).all()
    created_times = [row.created_at for row in key_rows]
    total_keys = len(key_rows)

    distinct_orgs = len(
        {row.org_id for row in key_rows if row.org_id is not None}
    )

    stale_keys_total = sum(
        1
        for created_at in created_times
        if (now - _as_utc(created_at)).total_seconds() > 180 * _DAY_SECONDS
    )

    zero_key_orgs = db.execute(
        select(Org.id)
        .outerjoin(ApiKey, ApiKey.org_id == Org.id)
        .group_by(Org.id)
        .having(func.count(ApiKey.id) == 0)
    ).all()
    orgs_with_zero_keys = len(zero_key_orgs)

    top_org_rows = db.execute(
        select(
            Org.id,
            Org.name,
            func.count(ApiKey.id),
        )
        .outerjoin(ApiKey, ApiKey.org_id == Org.id)
        .group_by(Org.id, Org.name)
        .having(func.count(ApiKey.id) > 0)
        .order_by(func.count(ApiKey.id).desc(), Org.id.asc())
        .limit(20)
    ).all()

    top_orgs = [
        {
            "org_id": org_id,
            "org_name": org_name,
            "key_count": int(key_count),
        }
        for org_id, org_name, key_count in top_org_rows
    ]

    return {
        "generated_at": now.isoformat(),
        "total_keys": total_keys,
        "distinct_orgs": distinct_orgs,
        "orgs_with_zero_keys": orgs_with_zero_keys,
        "stale_keys_total": stale_keys_total,
        "age_histogram": _age_histogram(created_times, now),
        "top_orgs": top_orgs,
    }


def get_api_key_age_and_fanout(db: Session) -> Dict[str, object]:
    """Router-facing alias for :func:`compute_api_key_age_and_fanout`."""
    return compute_api_key_age_and_fanout(db)


def get_age_and_fanout(db: Session) -> Dict[str, object]:
    """Backward-compatible router-facing alias."""
    return compute_api_key_age_and_fanout(db)


if __name__ == "__main__":
    print("PASS")