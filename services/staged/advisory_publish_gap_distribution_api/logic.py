"""logic.py -- publish-gap distribution over the real advisory data layer.

The computation is performed in Python after an ORM query so date arithmetic
remains portable across SQLite and Postgres. The router can wrap the returned
feed records with its response timestamp.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


BANDS = ("0", "1-7", "8-30", "31-90", "90+")


def _as_date(value: Any) -> Optional[date]:
    """Convert ORM date/datetime values to a comparable calendar date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.date()
    return None


def _band(lag_days: int) -> str:
    if lag_days <= 0:
        return "0"
    if lag_days <= 7:
        return "1-7"
    if lag_days <= 30:
        return "8-30"
    if lag_days <= 90:
        return "31-90"
    return "90+"


def publish_gap_distribution(db: Session) -> List[Dict[str, Any]]:
    """Return advisory counts, lag bands, and median/max lag for each feed."""
    rows = db.execute(
        select(
            VulnAdvisory.feed,
            VulnAdvisory.published_at,
            VulnAdvisory.fetched_at,
        ).order_by(VulnAdvisory.feed)
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}

    for feed, published_at, fetched_at in rows:
        feed_name = feed or "unknown"
        item = grouped.setdefault(
            feed_name,
            {
                "feed": feed_name,
                "advisory_count": 0,
                "bands": {band: 0 for band in BANDS},
                "lags": [],
            },
        )
        item["advisory_count"] += 1

        published_date = _as_date(published_at)
        fetched_date = _as_date(fetched_at)
        if published_date is None or fetched_date is None:
            continue

        lag_days = max(0, (fetched_date - published_date).days)
        item["bands"][_band(lag_days)] += 1
        item["lags"].append(lag_days)

    result: List[Dict[str, Any]] = []
    for item in grouped.values():
        lags = item.pop("lags")
        item["median_lag_days"] = float(median(lags)) if lags else 0.0
        item["max_lag_days"] = float(max(lags)) if lags else 0.0
        result.append(item)

    return result


# Compatibility names for routers using a more explicit computation name.
compute_publish_gap_distribution = publish_gap_distribution
get_publish_gap_distribution = publish_gap_distribution


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(that_engine)
    that_session_factory = sessionmaker(bind=that_engine, expire_on_commit=False)

    def override_get_session():
        that_session = that_session_factory()
        try:
            yield that_session
        finally:
            that_session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/advisories/publish-gap-distribution")
    def publish_gap_distribution_endpoint(db: Session = Depends(get_session)):
        return {
            "feeds": publish_gap_distribution(db),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    with that_session_factory() as that_session:
        that_session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="alpha",
                    summary="same-day advisory",
                    source_url="https://example.test/1",
                    published_at=datetime(2024, 1, 1),
                    fetched_at=datetime(2024, 1, 1),
                ),
                VulnAdvisory(
                    id=2,
                    feed="alpha",
                    summary="three-day advisory",
                    source_url="https://example.test/2",
                    published_at=datetime(2024, 1, 2),
                    fetched_at=datetime(2024, 1, 5),
                ),
                VulnAdvisory(
                    id=3,
                    feed="alpha",
                    summary="nineteen-day advisory",
                    source_url="https://example.test/3",
                    published_at=datetime(2024, 1, 1),
                    fetched_at=datetime(2024, 1, 20),
                ),
                VulnAdvisory(
                    id=4,
                    feed="beta",
                    summary="long-delay advisory",
                    source_url="https://example.test/4",
                    published_at=datetime(2024, 1, 1),
                    fetched_at=datetime(2024, 5, 1),
                ),
            ]
        )
        that_session.commit()

    with TestClient(that_app) as that_client:
        that_response = that_client.get("/api/advisories/publish-gap-distribution")
        assert that_response.status_code == 200
        that_payload = that_response.json()
        that_feeds = {item["feed"]: item for item in that_payload["feeds"]}
        assert sum(sum(item["bands"].values()) for item in that_payload["feeds"]) == 4
        assert that_feeds["alpha"]["bands"]["1-7"] == 1
        assert that_feeds["alpha"]["bands"]["8-30"] == 1
        assert that_feeds["beta"]["bands"]["90+"] == 1

    print("PASS")