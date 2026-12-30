"""Data and computation layer for advisory affected-range depth."""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Iterable, List, Mapping, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import Integer, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


BUCKETS = ("0", "1", "2", "3+")


def _range_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, list):
        return len(value)
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0
    return len(decoded) if isinstance(decoded, list) else 0


def advisory_range_depth(db: Session) -> Dict[str, Any]:
    rows = db.execute(
        select(
            VulnAdvisory.id,
            VulnAdvisory.package,
            VulnAdvisory.ecosystem,
            VulnAdvisory.severity,
            VulnAdvisory.affected_ranges,
        )
    ).all()

    counts = {bucket: 0 for bucket in BUCKETS}
    max_ranges = 0
    multi_range_packages = set()

    for _id, package, _ecosystem, _severity, affected_ranges in rows:
        number_of_ranges = _range_count(affected_ranges)
        bucket = "3+" if number_of_ranges >= 3 else str(number_of_ranges)
        counts[bucket] += 1
        max_ranges = max(max_ranges, number_of_ranges)
        if package is not None and number_of_ranges >= 2:
            multi_range_packages.add(package)

    total = sum(counts.values())
    by_bucket: List[Mapping[str, Any]] = [
        {
            "bucket": bucket,
            "count": counts[bucket],
            "pct": round((counts[bucket] / total) * 100.0, 2) if total else 0.0,
        }
        for bucket in BUCKETS
    ]

    return {
        "total": int(total),
        "by_bucket": by_bucket,
        "max_ranges": int(max_ranges),
        "multi_range_packages": int(len(multi_range_packages)),
    }


advisory_affected_range_count = advisory_range_depth
advisory_affected_range_counts = advisory_range_depth


if __name__ == "__main__":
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
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    def advisory_id() -> Optional[str]:
        column_type = VulnAdvisory.__table__.c.id.type
        if isinstance(column_type, Integer):
            return None
        if getattr(column_type, "python_type", None) is uuid.UUID:
            return str(uuid.uuid4())
        return uuid.uuid4().hex

    def affected_ranges_text(value: Optional[Iterable[Any]]) -> Optional[str]:
        if value is None:
            return None
        return json.dumps(list(value))

    with test_session_factory() as db:
        db.add_all(
            [
                VulnAdvisory(
                    id=advisory_id(),
                    feed="test-feed",
                    source_url="https://example.invalid/0",
                    package="pkg-zero",
                    ecosystem="pypi",
                    severity="low",
                    affected_ranges=affected_ranges_text(None),
                ),
                VulnAdvisory(
                    id=advisory_id(),
                    feed="test-feed",
                    source_url="https://example.invalid/1",
                    package="pkg-one",
                    ecosystem="pypi",
                    severity="medium",
                    affected_ranges=affected_ranges_text(["1.0"]),
                ),
                VulnAdvisory(
                    id=advisory_id(),
                    feed="test-feed",
                    source_url="https://example.invalid/2",
                    package="pkg-two",
                    ecosystem="npm",
                    severity="high",
                    affected_ranges=affected_ranges_text(["1.0", "2.0"]),
                ),
                VulnAdvisory(
                    id=advisory_id(),
                    feed="test-feed",
                    source_url="https://example.invalid/3",
                    package="pkg-three",
                    ecosystem="npm",
                    severity="critical",
                    affected_ranges=affected_ranges_text(["1.0", "2.0", "3.0"]),
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/vuln/advisory-range-depth")
    def advisory_range_depth_endpoint(session: Session = Depends(get_session)):
        return advisory_range_depth(session)

    def override_session():
        with test_session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_session

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/advisory-range-depth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        buckets = {item["bucket"]: item["count"] for item in payload["by_bucket"]}
        assert buckets["3+"] == 1
        assert buckets["0"] == 1

    print("PASS")