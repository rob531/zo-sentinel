"""Logic for the MCP server registry trust-score histogram API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


class TrustScoreBucket(BaseModel):
    bucket: int | str
    label: str
    count: int
    risk_tier_counts: Dict[str, int] = Field(default_factory=dict)


class TrustScoreHistogram(BaseModel):
    bucket_size: int
    generated_at: datetime
    buckets: list[TrustScoreBucket]
    total_servers: int
    scored_servers: int
    unassessed_servers: int
    never_assessed_servers: int


def _normalise_bucket_size(bucket_size: int) -> int:
    return max(1, min(50, int(bucket_size)))


def get_trust_score_histogram(
    db: Session, bucket_size: int = 10
) -> Dict[str, Any]:
    """Build a deterministic histogram from the real registry table."""
    bucket_size = _normalise_bucket_size(bucket_size)
    rows = db.execute(
        select(
            McpServerRegistry.trust_score,
            McpServerRegistry.risk_tier,
            McpServerRegistry.last_assessed,
        )
    ).all()

    bucket_rows: Dict[int, Dict[str, int]] = {}
    total_servers = 0
    scored_servers = 0
    unassessed_servers = 0
    never_assessed_servers = 0

    for trust_score, risk_tier, last_assessed in rows:
        total_servers += 1
        if last_assessed is None:
            never_assessed_servers += 1

        if trust_score is None:
            unassessed_servers += 1
            continue

        scored_servers += 1
        bucket = int(trust_score // bucket_size) * bucket_size
        tier_counts = bucket_rows.setdefault(bucket, {})
        tier = risk_tier or "unknown"
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

    buckets = []
    for bucket in sorted(bucket_rows):
        tier_counts = bucket_rows[bucket]
        buckets.append(
            {
                "bucket": bucket,
                "label": f"{bucket}-{bucket + bucket_size - 1}",
                "count": sum(tier_counts.values()),
                "risk_tier_counts": {
                    tier: tier_counts[tier] for tier in sorted(tier_counts)
                },
            }
        )

    return {
        "bucket_size": bucket_size,
        "generated_at": datetime.now(timezone.utc),
        "buckets": buckets,
        "total_servers": total_servers,
        "scored_servers": scored_servers,
        "unassessed_servers": unassessed_servers,
        "never_assessed_servers": never_assessed_servers,
    }


def build_trust_score_histogram(
    db: Session, bucket_size: int = 10
) -> Dict[str, Any]:
    return get_trust_score_histogram(db, bucket_size)


def _self_test() -> None:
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
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="self-test-0",
                trust_score=0,
                risk_tier="low",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="self-test-45",
                trust_score=45,
                risk_tier="medium",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="self-test-95",
                trust_score=95,
                risk_tier="high",
                last_assessed=datetime.now(timezone.utc),
            ),
            McpServerRegistry(
                server_id="self-test-unassessed",
                trust_score=None,
                risk_tier="unknown",
                last_assessed=None,
            ),
        ]
    )
    testing_session.commit()

    def override_session() -> Iterable[Session]:
        yield testing_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/registry/trust-score-histogram")
    def histogram(
        bucket_size: int = 10,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_trust_score_histogram(db, bucket_size)

    response = TestClient(that_app).get(
        "/api/registry/trust-score-histogram"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["scored_servers"] == 3
    assert payload["unassessed_servers"] == 1
    assert sum(
        bucket["count"]
        for bucket in payload["buckets"]
        if isinstance(bucket["bucket"], int)
    ) == payload["scored_servers"]
    assert payload["buckets"] == sorted(
        payload["buckets"], key=lambda bucket: bucket["bucket"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()