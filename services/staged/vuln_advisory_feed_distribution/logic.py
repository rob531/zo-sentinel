"""Logic for advisory feed distribution reporting."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def _timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def advisory_feed_distribution(db: Session) -> Dict[str, Any]:
    """Return advisory counts, package counts, severity buckets, and date ranges by feed."""
    severity_bucket = case(
        (func.lower(VulnAdvisory.severity) == "critical", "critical"),
        (func.lower(VulnAdvisory.severity) == "high", "high"),
        (
            func.lower(VulnAdvisory.severity).in_(("medium", "moderate")),
            "medium",
        ),
        (func.lower(VulnAdvisory.severity) == "low", "low"),
        else_="unknown",
    )

    rows = db.execute(
        select(
            VulnAdvisory.feed,
            func.count().label("advisories"),
            func.count(func.distinct(VulnAdvisory.package)).label("packages"),
            func.sum(case((severity_bucket == "critical", 1), else_=0)).label(
                "critical"
            ),
            func.sum(case((severity_bucket == "high", 1), else_=0)).label("high"),
            func.sum(case((severity_bucket == "medium", 1), else_=0)).label(
                "medium"
            ),
            func.sum(case((severity_bucket == "low", 1), else_=0)).label("low"),
            func.sum(case((severity_bucket == "unknown", 1), else_=0)).label(
                "unknown"
            ),
            func.min(VulnAdvisory.published_at).label("first_published_at"),
            func.max(VulnAdvisory.published_at).label("last_published_at"),
        ).group_by(VulnAdvisory.feed)
    ).all()

    feeds = []
    for row in rows:
        feeds.append(
            {
                "feed": row.feed,
                "advisories": int(row.advisories or 0),
                "packages": int(row.packages or 0),
                "severity_counts": {
                    "critical": int(row.critical or 0),
                    "high": int(row.high or 0),
                    "medium": int(row.medium or 0),
                    "low": int(row.low or 0),
                    "unknown": int(row.unknown or 0),
                },
                "first_published_at": _timestamp(row.first_published_at),
                "last_published_at": _timestamp(row.last_published_at),
            }
        )

    feeds.sort(key=lambda item: item["feed"] or "")
    return {"total_feeds": len(feeds), "feeds": feeds}


# Compatibility names for router and contract variants.
get_advisory_feed_distribution = advisory_feed_distribution
vuln_advisory_feed_distribution = advisory_feed_distribution
get_feed_distribution = advisory_feed_distribution
feed_distribution = advisory_feed_distribution
build_advisory_feed_distribution = advisory_feed_distribution


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    self_app = FastAPI()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    self_app.dependency_overrides[get_session] = override_get_session

    @self_app.get("/api/vuln/advisory-feed-distribution")
    def distribution_endpoint(db: Session = Depends(get_session)):
        return advisory_feed_distribution(db)

    session = TestSession()
    try:
        session.add_all(
            [
                VulnAdvisory(
                    id=9001,
                    feed="alpha",
                    package="pkg-a",
                    severity="critical",
                    published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    fetched_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    source_url="https://example.test/a",
                ),
                VulnAdvisory(
                    id=9002,
                    feed="alpha",
                    package="pkg-b",
                    severity="low",
                    published_at=datetime(2024, 2, 1, tzinfo=timezone.utc),
                    fetched_at=datetime(2024, 2, 2, tzinfo=timezone.utc),
                    source_url="https://example.test/b",
                ),
                VulnAdvisory(
                    id=9003,
                    feed="beta",
                    package="pkg-c",
                    severity="high",
                    published_at=datetime(2024, 3, 1, tzinfo=timezone.utc),
                    fetched_at=datetime(2024, 3, 2, tzinfo=timezone.utc),
                    source_url="https://example.test/c",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    response = TestClient(self_app).get("/api/vuln/advisory-feed-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_feeds"] == 2
    assert len(payload["feeds"]) == 2
    alpha = next(item for item in payload["feeds"] if item["feed"] == "alpha")
    assert alpha["advisories"] == 2
    assert alpha["severity_counts"]["critical"] == 1
    print("PASS")