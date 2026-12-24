"""Data and computation layer for registry last-seen versus last-scanned gaps."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


COHORTS = (
    "NEVER_SCANNED",
    "SCANNED_BEFORE_LAST_SEEN",
    "GAP_UNDER_1D",
    "GAP_1_7D",
    "GAP_OVER_7D",
)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _cohort_and_gap(
    last_seen: Optional[datetime],
    last_scanned: Optional[datetime],
) -> Tuple[str, int]:
    if last_scanned is None:
        return "NEVER_SCANNED", 0

    seen = _utc(last_seen)
    scanned = _utc(last_scanned)

    if seen is None:
        age = max(0.0, (datetime.now(timezone.utc) - scanned).total_seconds())
        if age < 86_400:
            return "GAP_UNDER_1D", int(age)
        if age <= 7 * 86_400:
            return "GAP_1_7D", int(age)
        return "GAP_OVER_7D", int(age)

    if scanned < seen:
        return "SCANNED_BEFORE_LAST_SEEN", 0

    gap = max(0, int((scanned - seen).total_seconds()))
    if gap < 86_400:
        return "GAP_UNDER_1D", gap
    if gap <= 7 * 86_400:
        return "GAP_1_7D", gap
    return "GAP_OVER_7D", gap


def last_seen_vs_scanned_gap(
    db: Session,
    days: int = 30,
    sample_limit: int = 50,
) -> Dict[str, Any]:
    """Build gap cohorts from the authoritative MCP server registry."""
    if days < 0:
        raise ValueError("days must be non-negative")

    rows = db.execute(select(McpServerRegistry)).scalars().all()
    counts = {cohort: 0 for cohort in COHORTS}
    sample: List[Dict[str, Any]] = []
    stale_count = 0
    stale_after = days * 86_400

    for server in sorted(rows, key=lambda row: str(row.server_id)):
        cohort, gap_seconds = _cohort_and_gap(server.last_seen, server.last_scanned)
        counts[cohort] += 1

        if (
            cohort == "NEVER_SCANNED"
            or cohort == "SCANNED_BEFORE_LAST_SEEN"
            or gap_seconds > stale_after
        ):
            stale_count += 1

        if len(sample) < sample_limit:
            sample.append(
                {
                    "server_id": server.server_id,
                    "last_seen": _iso(server.last_seen),
                    "last_scanned": _iso(server.last_scanned),
                    "gap_seconds": gap_seconds,
                }
            )

    total = len(rows)
    buckets = [
        {
            "cohort": cohort,
            "count": counts[cohort],
            "pct": round((counts[cohort] / total * 100.0), 2) if total else 0.0,
        }
        for cohort in COHORTS
    ]

    return {
        "days": days,
        "total_servers": total,
        "buckets": buckets,
        "stale_fraction": (stale_count / total) if total else 0.0,
        "sample": sample,
    }


compute_last_seen_vs_scanned_gap = last_seen_vs_scanned_gap
get_last_seen_vs_scanned_gap = last_seen_vs_scanned_gap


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with TestingSession() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="never-scanned",
                    last_seen=now,
                    last_scanned=None,
                    scan_count=0,
                    risk_tier="unknown",
                ),
                McpServerRegistry(
                    server_id="scanned-before-seen",
                    last_seen=now,
                    last_scanned=now - timedelta(hours=1),
                    scan_count=1,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="same-day",
                    last_seen=now - timedelta(hours=2),
                    last_scanned=now,
                    scan_count=1,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="ten-day-gap",
                    last_seen=now - timedelta(days=11),
                    last_scanned=now - timedelta(days=1),
                    scan_count=1,
                    risk_tier="high",
                ),
            ]
        )
        db.commit()

    def override_session():
        with TestingSession() as db:
            yield db

    test_app = FastAPI()

    @test_app.get("/api/registry/last-seen-vs-scanned-gap")
    def registry_gap(days: int = 30, db: Session = Depends(get_session)):
        return last_seen_vs_scanned_gap(db, days)

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get(
            "/api/registry/last-seen-vs-scanned-gap",
            params={"days": 7},
        )
        assert response.status_code == 200
        payload = response.json()
        bucket_map = {bucket["cohort"]: bucket["count"] for bucket in payload["buckets"]}
        assert all(cohort in bucket_map for cohort in COHORTS)
        assert bucket_map["NEVER_SCANNED"] == 1
        assert bucket_map["SCANNED_BEFORE_LAST_SEEN"] == 1
        assert 0 <= payload["stale_fraction"] <= 1

    print("PASS")