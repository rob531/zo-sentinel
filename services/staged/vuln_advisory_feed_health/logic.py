"""logic.py – data/computation for the vuln_advisory_feed_health service.

Provides a single pure function that aggregates vulnerability advisory health
metrics per feed.  The function operates over a real SQLAlchemy Session
(imported from the app's data layer) and returns a JSON‑serialisable dict
matching the router's response model.
"""

from __future__ import annotations

import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import VulnAdvisory, VulnLink


def get_feed_health(db: Session, days: int) -> Dict:
    """Return health metrics for each advisory feed.

    The ``days`` window is applied to ``VulnAdvisory.fetched_at``.  For each
    distinct ``feed`` the result contains:

    * advisory_count – total advisories in the window
    * severities – histogram with keys ``critical``, ``high``, ``medium``,
      ``low`` (missing severities are reported as ``0``)
    * linked_servers – count of distinct ``VulnLink.server_id`` values
    * last_fetched_at – newest ``fetched_at`` timestamp for the feed
    """
    cutoff = datetime.datetime.utcnow() - datetime.timedelta(days=days)

    # Core aggregation: count advisories, newest fetched_at, distinct linked servers
    core_stmt = (
        select(
            VulnAdvisory.feed,
            func.count().label("advisory_count"),
            func.max(VulnAdvisory.fetched_at).label("last_fetched_at"),
            func.count(func.distinct(VulnLink.server_id)).label("linked_servers"),
        )
        .outerjoin(VulnLink, VulnLink.advisory_id == VulnAdvisory.id)
        .where(VulnAdvisory.fetched_at >= cutoff)
        .group_by(VulnAdvisory.feed)
    )
    core_rows = db.execute(core_stmt).all()

    # Severity histogram per feed
    sev_stmt = (
        select(
            VulnAdvisory.feed,
            VulnAdvisory.severity,
            func.count().label("c"),
        )
        .where(VulnAdvisory.fetched_at >= cutoff)
        .group_by(VulnAdvisory.feed, VulnAdvisory.severity)
    )
    sev_rows = db.execute(sev_stmt).all()

    # Build severity map: feed -> {severity: count}
    severity_map: Dict[str, Dict[str, int]] = {}
    for feed, severity, cnt in sev_rows:
        sev_key = (severity or "").lower()
        if feed not in severity_map:
            severity_map[feed] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        if sev_key in severity_map[feed]:
            severity_map[feed][sev_key] = int(cnt)

    # Assemble final payload
    feeds: List[Dict] = []
    for feed, advisory_cnt, last_fetched, linked_srv_cnt in core_rows:
        feeds.append(
            {
                "feed": feed,
                "advisory_count": int(advisory_cnt),
                "severities": severity_map.get(
                    feed,
                    {"critical": 0, "high": 0, "medium": 0, "low": 0},
                ),
                "linked_servers": int(linked_srv_cnt),
                "last_fetched_at": (
                    last_fetched.isoformat() if last_fetched is not None else None
                ),
            }
        )

    return {"days": days, "feeds": feeds}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds an in‑memory SQLite DB, seeds a few rows, runs the
    # aggregation and asserts expected values.  It mirrors the contract's
    # expectations and prints exactly ``PASS`` on success.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the declarative base from the app's DB module.
    from app.db import Base  # type: ignore

    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    Base.metadata.create_all(engine)

    now = datetime.datetime.utcnow()
    with SessionLocal() as sess:
        # Feed A – two advisories, different severities
        adv_a1 = VulnAdvisory(
            id=1,
            feed="feedA",
            summary="adv A1",
            severity="high",
            ecosystem="npm",
            package="pkgA",
            affected_ranges="[]",
            aliases="[]",
            source_url="http://example.com/a1",
            published_at=now - datetime.timedelta(days=2),
            fetched_at=now - datetime.timedelta(days=1),
            identities="{}",
            content_hash="hash1",
        )
        adv_a2 = VulnAdvisory(
            id=2,
            feed="feedA",
            summary="adv A2",
            severity="low",
            ecosystem="npm",
            package="pkgB",
            affected_ranges="[]",
            aliases="[]",
            source_url="http://example.com/a2",
            published_at=now - datetime.timedelta(days=3),
            fetched_at=now - datetime.timedelta(hours=12),
            identities="{}",
            content_hash="hash2",
        )
        # Feed B – one advisory
        adv_b1 = VulnAdvisory(
            id=3,
            feed="feedB",
            summary="adv B1",
            severity="critical",
            ecosystem="pypi",
            package="pkgC",
            affected_ranges="[]",
            aliases="[]",
            source_url="http://example.com/b1",
            published_at=now - datetime.timedelta(days=5),
            fetched_at=now - datetime.timedelta(days=4),
            identities="{}",
            content_hash="hash3",
        )
        sess.add_all([adv_a1, adv_a2, adv_b1])

        # One link for adv_a1
        link1 = VulnLink(
            id=1,
            advisory_id=1,
            server_id=42,
            match_basis="cve",
            match_value="CVE-1234",
            match_confidence=0.99,
            linked_at=now - datetime.timedelta(hours=6),
        )
        sess.add(link1)

        sess.commit()

        result = get_feed_health(sess, days=30)

        # Basic shape checks
        assert result["days"] == 30
        assert isinstance(result["feeds"], list)
        assert len(result["feeds"]) == 2

        # Locate feedA entry
        feed_a = next(f for f in result["feeds"] if f["feed"] == "feedA")
        assert feed_a["advisory_count"] == 2
        assert sum(feed_a["severities"].values()) == 2
        assert feed_a["linked_servers"] == 1
        assert feed_a["last_fetched_at"] is not None

        # Locate feedB entry
        feed_b = next(f for f in result["feeds"] if f["feed"] == "feedB")
        assert feed_b["advisory_count"] == 1
        assert sum(feed_b["severities"].values()) == 1
        assert feed_b["linked_servers"] == 0
        assert feed_b["last_fetched_at"] is not None

        print("PASS")