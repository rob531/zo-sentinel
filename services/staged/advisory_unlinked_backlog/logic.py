"""Logic for the advisory unlinked backlog service."""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


def get_advisory_backlog(db: Session, lookback_days: int = 30) -> Dict[str, Any]:
    """Return the per-feed advisory backlog for recently fetched advisories."""
    try:
        days = int(lookback_days)
    except (TypeError, ValueError) as exc:
        raise ValueError("lookback_days must be an integer") from exc
    if days <= 0:
        raise ValueError("lookback_days must be greater than zero")

    cutoff = datetime.utcnow() - timedelta(days=days)

    rows = db.execute(
        select(
            VulnAdvisory.id,
            VulnAdvisory.feed,
            VulnLink.id,
            VulnLink.match_confidence,
        )
        .outerjoin(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .where(VulnAdvisory.fetched_at >= cutoff)
        .order_by(VulnAdvisory.feed, VulnAdvisory.id, VulnLink.id)
    ).all()

    advisories_by_feed: Dict[str, set] = {}
    links_by_advisory: Dict[Any, List[float]] = {}

    for advisory_id, feed, link_id, confidence in rows:
        feed_name = str(feed) if feed is not None else "unknown"
        advisories_by_feed.setdefault(feed_name, set()).add(advisory_id)
        if link_id is not None:
            links_by_advisory.setdefault(advisory_id, []).append(float(confidence))

    feeds: List[Dict[str, Any]] = []
    unlinked_ids: List[str] = []

    for feed in sorted(advisories_by_feed):
        advisory_ids = advisories_by_feed[feed]
        advisory_count = len(advisory_ids)
        feed_unlinked = [
            advisory_id
            for advisory_id in advisory_ids
            if advisory_id not in links_by_advisory
        ]
        unlinked_count = len(feed_unlinked)
        unlinked_ids.extend(str(advisory_id) for advisory_id in feed_unlinked)

        confidences = [
            confidence
            for advisory_id in advisory_ids
            for confidence in links_by_advisory.get(advisory_id, [])
        ]
        median_link_confidence: Optional[float] = (
            float(median(confidences)) if confidences else None
        )

        feeds.append(
            {
                "feed": feed,
                "advisory_count": advisory_count,
                "unlinked_count": unlinked_count,
                "unlinked_pct": (
                    float(unlinked_count) * 100.0 / advisory_count
                    if advisory_count
                    else 0.0
                ),
                "median_link_confidence": median_link_confidence,
            }
        )

    unlinked_examples = sorted(set(unlinked_ids), key=str)[:10]

    return {
        "feeds": feeds,
        "unlinked_examples": unlinked_examples,
        "lookback_days": days,
    }


def advisory_backlog(db: Session, lookback_days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the advisory backlog computation."""
    return get_advisory_backlog(db, lookback_days=lookback_days)


def build_advisory_backlog(db: Session, lookback_days: int = 30) -> Dict[str, Any]:
    """Compatibility alias for the advisory backlog computation."""
    return get_advisory_backlog(db, lookback_days=lookback_days)


def get_advisory_unlinked_backlog(
    db: Session, lookback_days: int = 30
) -> Dict[str, Any]:
    """Compatibility alias for the advisory unlinked backlog computation."""
    return get_advisory_backlog(db, lookback_days=lookback_days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    VulnLink.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    seed_db = SessionLocal()
    now = datetime.utcnow()
    advisory_rows = [
        (1, "alpha", now),
        (2, "alpha", now),
        (3, "alpha", now),
        (4, "beta", now),
        (5, "beta", now),
        (6, "beta", now),
    ]
    for advisory_id, feed, fetched_at in advisory_rows:
        seed_db.add(
            VulnAdvisory(
                id=advisory_id,
                feed=feed,
                source_url=f"https://example.invalid/{feed}/{advisory_id}",
                fetched_at=fetched_at,
            )
        )
    seed_db.flush()
    for link_id, advisory_id, confidence in [
        (1, 1, 0.95),
        (2, 2, 0.85),
        (3, 4, 0.90),
    ]:
        seed_db.add(
            VulnLink(
                id=link_id,
                advisory_id=advisory_id,
                server_id=100 + link_id,
                match_basis="package",
                match_confidence=confidence,
                match_value=f"package-{link_id}",
                linked_at=now,
            )
        )
    seed_db.commit()
    seed_db.close()

    test_app = FastAPI()

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/vuln/advisory-backlog")
    def advisory_backlog_endpoint(session: Session = Depends(get_session)):
        return get_advisory_backlog(session)

    response = TestClient(test_app).get("/api/vuln/advisory-backlog")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["feeds"]) == 2
    assert {feed["unlinked_count"] for feed in payload["feeds"]} == {2, 1}
    assert isinstance(payload["unlinked_examples"], list)
    assert all(isinstance(item, str) for item in payload["unlinked_examples"])
    print("PASS")