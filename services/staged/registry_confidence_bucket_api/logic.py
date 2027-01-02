from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BUCKETS = (
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
    "NULL",
)


def confidence_bucket_histogram(db: Session) -> Dict[str, Any]:
    """Summarize registry confidence buckets, verdicts, and mean confidence."""
    bucket = case(
        (McpServerRegistry.confidence >= 0.8, "0.8-1.0"),
        (McpServerRegistry.confidence >= 0.6, "0.6-0.8"),
        (McpServerRegistry.confidence >= 0.4, "0.4-0.6"),
        (McpServerRegistry.confidence >= 0.2, "0.2-0.4"),
        (McpServerRegistry.confidence >= 0.0, "0.0-0.2"),
        else_="NULL",
    )

    rows = db.execute(
        select(
            bucket,
            McpServerRegistry.verdict,
            func.count(),
            func.sum(McpServerRegistry.confidence),
            func.count(McpServerRegistry.confidence),
        )
        .group_by(bucket, McpServerRegistry.verdict)
    ).all()

    bucket_counts = {name: 0 for name in _BUCKETS}
    verdict_counts: Dict[str, int] = {}
    total = 0
    confidence_sum = 0.0
    confidence_count = 0

    for bucket_name, verdict, count, group_sum, group_count in rows:
        count = int(count or 0)
        total += count
        bucket_counts[bucket_name] = bucket_counts.get(bucket_name, 0) + count

        verdict_name = verdict or "unknown"
        verdict_counts[verdict_name] = verdict_counts.get(verdict_name, 0) + count

        if group_count:
            confidence_count += int(group_count)
            confidence_sum += float(group_sum or 0.0)

    buckets: List[Dict[str, Any]] = [
        {"bucket": name, "count": bucket_counts[name]} for name in _BUCKETS
    ]
    by_verdict: List[Dict[str, Any]] = [
        {"verdict": verdict, "count": count}
        for verdict, count in sorted(verdict_counts.items())
    ]

    mean_confidence: Optional[float] = (
        confidence_sum / confidence_count if confidence_count else None
    )

    return {
        "total": total,
        "buckets": buckets,
        "by_verdict": by_verdict,
        "mean_confidence": mean_confidence,
    }


def get_confidence_buckets(db: Session) -> Dict[str, Any]:
    return confidence_bucket_histogram(db)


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
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="confidence-0", confidence=0.0),
                McpServerRegistry(server_id="confidence-35", confidence=0.35),
                McpServerRegistry(server_id="confidence-50", confidence=0.5),
                McpServerRegistry(server_id="confidence-95", confidence=0.95),
                McpServerRegistry(server_id="confidence-null", confidence=None),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/confidence-buckets")
    def registry_confidence_buckets(db: Session = Depends(get_session)):
        return get_confidence_buckets(db)

    response = TestClient(that_app).get("/api/registry/confidence-buckets")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5

    buckets = {item["bucket"]: item["count"] for item in payload["buckets"]}
    assert buckets["0.2-0.4"] == 1
    assert buckets["NULL"] == 1

    print("PASS")