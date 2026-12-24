"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative application registry through the real SQLAlchemy
session and keeps the router focused on response construction.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BANDS = ("0", "1", "2-3", "4-9", "10+")


def _band_for_scan_count(scan_count: Any) -> str:
    value = 0 if scan_count is None else max(0, int(scan_count))
    if value == 0:
        return "0"
    if value == 1:
        return "1"
    if value <= 3:
        return "2-3"
    if value <= 9:
        return "4-9"
    return "10+"


def _scan_rows(db: Session):
    return db.execute(
        select(
            McpServerRegistry.scan_count,
            McpServerRegistry.registry_source,
        )
    ).all()


def get_scan_count_buckets(db: Session) -> List[Dict[str, Any]]:
    """Return the five scan-count bands and their most common registry source."""
    source_counts: Dict[str, Counter[str]] = {band: Counter() for band in _BANDS}
    band_counts: Counter[str] = Counter()

    for scan_count, registry_source in _scan_rows(db):
        band = _band_for_scan_count(scan_count)
        band_counts[band] += 1
        source_counts[band][registry_source or "unknown"] += 1

    buckets: List[Dict[str, Any]] = []
    for band in _BANDS:
        sources = source_counts[band]
        if sources:
            top_source, source_count = sorted(
                sources.items(), key=lambda item: (-item[1], item[0])
            )[0]
        else:
            top_source, source_count = None, 0

        buckets.append(
            {
                "band": band,
                "count": int(band_counts[band]),
                "top_source": top_source,
                "source_count": int(source_count),
            }
        )

    return buckets


def get_never_scanned_count(db: Session) -> int:
    """Count registry servers that have never been scanned."""
    count = 0
    for scan_count, _ in _scan_rows(db):
        if scan_count is None or int(scan_count) <= 0:
            count += 1
    return count


def get_registry_scan_count_buckets(db: Session) -> Dict[str, Any]:
    """Return the complete scan-count bucket summary for the registry."""
    buckets = get_scan_count_buckets(db)
    return {
        "total_servers": sum(bucket["count"] for bucket in buckets),
        "buckets": buckets,
        "never_scanned_count": get_never_scanned_count(db),
    }


if __name__ == "__main__":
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
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        for index, scan_count in enumerate((0, 1, 2, 7, 40), start=1):
            test_db.add(
                McpServerRegistry(
                    server_id=f"test-server-{index}",
                    scan_count=scan_count,
                    registry_source="test-source",
                )
            )
        test_db.commit()

        test_app = FastAPI()

        def override_get_session():
            yield test_db

        test_app.dependency_overrides[get_session] = override_get_session

        @test_app.get("/api/registry/scan-count-buckets")
        def scan_count_buckets_endpoint(session=Depends(get_session)):
            return get_registry_scan_count_buckets(session)

        response = TestClient(test_app).get("/api/registry/scan-count-buckets")
        payload = response.json()
        assert response.status_code == 200
        assert payload["total_servers"] == 5
        assert payload["never_scanned_count"] == 1
        assert len(payload["buckets"]) == 5
        assert len({bucket["band"] for bucket in payload["buckets"]}) == 5
        assert next(
            bucket["count"]
            for bucket in payload["buckets"]
            if bucket["band"] == "10+"
        ) == 1

    print("PASS")