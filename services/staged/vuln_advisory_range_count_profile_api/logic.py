"""Data and computation layer for vulnerability advisory range profiling."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory


_RANGE_BUCKETS = ("0", "1", "2", "3-5", "6+")
_BUCKET_LABELS = {
    0: "0",
    1: "1",
    2: "2",
}


def _range_count(value: Any) -> int:
    """Return the number of ranges in an affected_ranges JSON value."""
    if value is None:
        return 0

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            value = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return 0

    if isinstance(value, (list, tuple)):
        return len(value)
    return 0


def _bucket_for(count: int) -> str:
    if count in _BUCKET_LABELS:
        return _BUCKET_LABELS[count]
    if count <= 5:
        return "3-5"
    return "6+"


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return bool(value)
    return True


def profile_advisory_ranges(db: Session) -> Dict[str, Any]:
    """Profile advisory affected-range counts, severity, and feed distribution."""
    rows = db.execute(
        select(
            VulnAdvisory.affected_ranges,
            VulnAdvisory.severity,
            VulnAdvisory.feed,
            VulnAdvisory.aliases,
            VulnAdvisory.identities,
        )
    ).all()

    bucket_counts = {bucket: 0 for bucket in _RANGE_BUCKETS}
    severity_counts: Dict[str, int] = {}
    feed_counts: Dict[str, int] = {}
    missing_range_count = 0

    for affected_ranges, severity, feed, aliases, identities in rows:
        count = _range_count(affected_ranges)
        bucket = _bucket_for(count)
        bucket_counts[bucket] += 1

        if count == 0:
            missing_range_count += 1

        severity_key = severity or "unknown"
        feed_key = feed or "unknown"
        severity_counts[severity_key] = severity_counts.get(severity_key, 0) + 1
        feed_counts[feed_key] = feed_counts.get(feed_key, 0) + 1

        # Alias and identity presence is deliberately tolerated independently of
        # range parsing; malformed optional metadata must not affect the profile.
        _has_value(aliases)
        _has_value(identities)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_advisories": len(rows),
        "range_buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in _RANGE_BUCKETS
        ],
        "severity_counts": severity_counts,
        "feed_counts": feed_counts,
        "missing_range_count": missing_range_count,
    }


advisory_range_profile = profile_advisory_ranges
build_advisory_range_profile = profile_advisory_ranges
get_advisory_range_profile = profile_advisory_ranges


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    advisories = [
        VulnAdvisory(
            id=1,
            feed="test-feed",
            summary="empty",
            severity="low",
            ecosystem="npm",
            package="empty-package",
            affected_ranges=[],
            aliases=[],
            source_url="https://example.test/1",
            fetched_at=datetime.now(timezone.utc),
            identities=[],
            content_hash="hash-1",
        ),
        VulnAdvisory(
            id=2,
            feed="test-feed",
            summary="one",
            severity="medium",
            ecosystem="npm",
            package="one-package",
            affected_ranges=["1.0.0"],
            aliases=["CVE-TEST-2"],
            source_url="https://example.test/2",
            fetched_at=datetime.now(timezone.utc),
            identities=["one"],
            content_hash="hash-2",
        ),
        VulnAdvisory(
            id=3,
            feed="other-feed",
            summary="two",
            severity="high",
            ecosystem="pypi",
            package="two-package",
            affected_ranges=[{"version": "1"}, {"version": "2"}],
            aliases=[],
            source_url="https://example.test/3",
            fetched_at=datetime.now(timezone.utc),
            identities=[],
            content_hash="hash-3",
        ),
        VulnAdvisory(
            id=4,
            feed="other-feed",
            summary="four",
            severity="critical",
            ecosystem="pypi",
            package="four-package",
            affected_ranges=[
                {"version": "1"},
                {"version": "2"},
                {"version": "3"},
                {"version": "4"},
            ],
            aliases=["CVE-TEST-4"],
            source_url="https://example.test/4",
            fetched_at=datetime.now(timezone.utc),
            identities=["four"],
            content_hash="hash-4",
        ),
    ]

    with SessionLocal() as db:
        db.add_all(advisories)
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/vuln/advisory-range-profile")
    def advisory_range_profile_endpoint(db: Session = Depends(get_session)):
        return profile_advisory_ranges(db)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/advisory-range-profile")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_advisories"] == 4
        assert sum(item["count"] for item in payload["range_buckets"]) == 4
        assert payload["missing_range_count"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()