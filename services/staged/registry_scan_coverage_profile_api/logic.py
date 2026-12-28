"""Logic for the registry scan-coverage profile API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_STALENESS_BUCKETS = ("0-7d", "8-30d", "31-90d", "90d+", "never")


def scan_coverage_profile(db: Session) -> Dict[str, Any]:
    """Compute scan coverage and registry staleness from the real registry."""
    now = datetime.now(timezone.utc)
    rows = db.execute(select(McpServerRegistry)).scalars().all()

    total = len(rows)
    scanned = 0
    source_values: Dict[str, List[int]] = {}
    staleness = {bucket: 0 for bucket in _STALENESS_BUCKETS}

    for row in rows:
        scan_count = int(row.scan_count or 0)
        is_scanned = scan_count > 0
        if is_scanned:
            scanned += 1

        source = row.registry_source or "unknown"
        source_values.setdefault(source, []).append(scan_count)

        if row.last_scanned is None:
            staleness["never"] += 1
            continue

        last_scanned = row.last_scanned
        if last_scanned.tzinfo is None:
            last_scanned = last_scanned.replace(tzinfo=timezone.utc)

        age_days = max(0, int((now - last_scanned).total_seconds() // 86400))
        if age_days <= 7:
            staleness["0-7d"] += 1
        elif age_days <= 30:
            staleness["8-30d"] += 1
        elif age_days <= 90:
            staleness["31-90d"] += 1
        else:
            staleness["90d+"] += 1

    by_source: List[Dict[str, Any]] = []
    for source in sorted(source_values):
        counts = source_values[source]
        source_total = len(counts)
        source_scanned = sum(1 for count in counts if count > 0)
        by_source.append(
            {
                "registry_source": source,
                "total": source_total,
                "scanned": source_scanned,
                "avg_scan_count": round(sum(counts) / source_total, 2),
            }
        )

    return {
        "total": total,
        "scanned": scanned,
        "never_scanned": total - scanned,
        "coverage_pct": round((scanned / total * 100) if total else 0.0, 2),
        "by_source": by_source,
        "staleness_buckets": staleness,
    }


def get_scan_coverage_profile(db: Session) -> Dict[str, Any]:
    """Compatibility name for the scan-coverage profile computation."""
    return scan_coverage_profile(db)


def build_scan_coverage_profile(db: Session) -> Dict[str, Any]:
    """Compatibility name for the scan-coverage profile computation."""
    return scan_coverage_profile(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    test_session_factory = sessionmaker(bind=engine)

    with test_session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-never",
                    name="never scanned",
                    registry_source="source-a",
                    scan_count=0,
                    last_scanned=None,
                ),
                McpServerRegistry(
                    server_id="self-test-today",
                    name="scanned today",
                    registry_source="source-a",
                    scan_count=3,
                    last_scanned=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-45-days",
                    name="scanned 45 days ago",
                    registry_source="source-b",
                    scan_count=1,
                    last_scanned=datetime.now(timezone.utc) - timedelta(days=45),
                ),
                McpServerRegistry(
                    server_id="self-test-200-days",
                    name="scanned 200 days ago",
                    registry_source="source-b",
                    scan_count=2,
                    last_scanned=datetime.now(timezone.utc) - timedelta(days=200),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/scan-coverage/profile")
    def profile(db: Session = Depends(get_session)):
        return scan_coverage_profile(db)

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/scan-coverage/profile")
        payload = response.json()
        assert response.status_code == 200
        assert payload["total"] == 4
        assert payload["never_scanned"] == 1
        assert payload["staleness_buckets"]["90d+"] == 1

    print("PASS")