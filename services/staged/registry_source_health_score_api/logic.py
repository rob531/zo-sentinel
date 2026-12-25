"""logic.py -- the service's data/computation layer for registry source health."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def source_health_rollup(db: Session, min_servers: int = 0) -> Dict[str, Any]:
    """Compute per-registry-source health metrics from the real registry."""
    rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.trust_score,
            McpServerRegistry.confidence,
            McpServerRegistry.verdict,
        )
    ).all()

    grouped: Dict[str, List[Any]] = {}
    for registry_source, trust_score, confidence, verdict in rows:
        source = registry_source or "unknown"
        grouped.setdefault(source, []).append((trust_score, confidence, verdict))

    sources: List[Dict[str, Any]] = []
    for registry_source, source_rows in grouped.items():
        if len(source_rows) < min_servers:
            continue

        trust_scores = [
            float(row[0]) for row in source_rows if row[0] is not None
        ]
        confidences = [
            float(row[1]) for row in source_rows if row[1] is not None
        ]
        verdict_counts: Dict[str, int] = {}
        for _, _, verdict in source_rows:
            key = verdict or "unknown"
            verdict_counts[key] = verdict_counts.get(key, 0) + 1

        sources.append(
            {
                "registry_source": registry_source,
                "server_count": len(source_rows),
                "avg_trust_score": (
                    sum(trust_scores) / len(trust_scores)
                    if trust_scores
                    else None
                ),
                "median_confidence": (
                    float(median(confidences)) if confidences else None
                ),
                "verdict_counts": verdict_counts,
                "unscored_count": len(source_rows) - len(trust_scores),
            }
        )

    sources.sort(key=lambda item: (-item["server_count"], item["registry_source"]))
    return {
        "sources": sources,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_source_health(db: Session, min_servers: int = 0) -> Dict[str, Any]:
    """Compatibility name for callers using the service's read endpoint."""
    return source_health_rollup(db, min_servers)


def compute_source_health(db: Session, min_servers: int = 0) -> Dict[str, Any]:
    """Compatibility name for direct computation callers."""
    return source_health_rollup(db, min_servers)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    test_db = TestingSession()
    McpServerRegistry.__table__.create(bind=engine)

    test_db.add_all(
        [
            McpServerRegistry(
                server_id="seed-1",
                registry_source="alpha",
                trust_score=0.90,
                confidence=0.80,
                verdict="trusted",
            ),
            McpServerRegistry(
                server_id="seed-2",
                registry_source="alpha",
                trust_score=0.70,
                confidence=0.90,
                verdict="trusted",
            ),
            McpServerRegistry(
                server_id="seed-3",
                registry_source="beta",
                trust_score=0.50,
                confidence=0.60,
                verdict="review",
            ),
            McpServerRegistry(
                server_id="seed-4",
                registry_source="beta",
                trust_score=None,
                confidence=0.40,
                verdict="review",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/source-health")
    def registry_source_health(
        min_servers: int = Query(default=0),
        db: Session = Depends(get_session),
    ):
        return source_health_rollup(db, min_servers)

    response = TestClient(that_app).get("/api/registry/source-health")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["sources"]) == 2
    assert sum(source["server_count"] for source in payload["sources"]) == 4
    seeded_verdicts = {"trusted", "review"}
    assert {
        verdict
        for source in payload["sources"]
        for verdict in source["verdict_counts"]
    } == seeded_verdicts
    print("PASS")