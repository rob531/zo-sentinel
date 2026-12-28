"""logic.py -- trust-score bucket computation for the registry service."""
from __future__ import annotations

from typing import Dict, List

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKETS = (
    "unscored",
    "0-20",
    "20-40",
    "40-60",
    "60-80",
    "80-100",
    "100-101",
)


def _bucket_for_score(score: float | None) -> str:
    if score is None:
        return "unscored"
    if score < 20:
        return "0-20"
    if score < 40:
        return "20-40"
    if score < 60:
        return "40-60"
    if score < 80:
        return "60-80"
    if score <= 100:
        return "80-100"
    return "100-101"


def get_trust_score_buckets(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Return trust-score buckets and registry risk-tier counts."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.trust_score,
            McpServerRegistry.verdict,
            McpServerRegistry.confidence,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_assessed,
            McpServerRegistry.last_seen,
        )
    ).all()

    bucket_counts = {bucket: 0 for bucket in BUCKETS}
    tier_counts: Dict[str, int] = {}
    unscored = 0

    for _server_id, _name, trust_score, _verdict, _confidence, risk_tier, _last_assessed, _last_seen in rows:
        bucket = _bucket_for_score(trust_score)
        bucket_counts[bucket] += 1
        if trust_score is None:
            unscored += 1

        tier = risk_tier or "unknown"
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

    buckets: List[Dict[str, object]] = [
        {"bucket": bucket, "count": bucket_counts[bucket]} for bucket in BUCKETS
    ]
    tiers: List[Dict[str, object]] = [
        {"risk_tier": tier, "count": tier_counts[tier]}
        for tier in sorted(tier_counts)
    ]

    return {
        "buckets": buckets,
        "tiers": tiers,
        "total_servers": len(rows),
        "unscored": unscored,
    }


def trust_score_buckets(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Compatibility alias for the trust-score bucket computation."""
    return get_trust_score_buckets(db)


def get_registry_trust_score_buckets(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Compatibility alias for the registry trust-score bucket computation."""
    return get_trust_score_buckets(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    that_app = FastAPI()

    @that_app.get("/api/registry/trust-score-buckets")
    def trust_score_buckets_endpoint(db: Session = Depends(get_session)):
        return get_trust_score_buckets(db)

    def override_get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    that_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    name="Self test 1",
                    trust_score=5.0,
                    verdict="safe",
                    confidence=0.9,
                    risk_tier="low",
                    last_assessed=datetime.now(timezone.utc),
                    last_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    name="Self test 2",
                    trust_score=45.0,
                    verdict="caution",
                    confidence=0.8,
                    risk_tier="medium",
                    last_assessed=datetime.now(timezone.utc),
                    last_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    name="Self test 3",
                    trust_score=85.0,
                    verdict="safe",
                    confidence=0.95,
                    risk_tier="low",
                    last_assessed=datetime.now(timezone.utc),
                    last_seen=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-4",
                    name="Self test 4",
                    trust_score=None,
                    verdict="unknown",
                    confidence=None,
                    risk_tier="unknown",
                    last_assessed=None,
                    last_seen=None,
                ),
            ]
        )
        db.commit()

    response = TestClient(that_app).get("/api/registry/trust-score-buckets")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert payload["unscored"] == 1

    counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
    assert counts["unscored"] == 1
    assert counts["0-20"] == 1
    assert counts["40-60"] == 1
    assert counts["80-100"] == 1
    print("PASS")