"""Data and computation layer for trust-score/tier divergence reporting."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


def _trust_band(score: Any) -> str:
    if score is None:
        return "LOW"
    value = float(score)
    if value >= 70:
        return "HIGH"
    if value >= 40:
        return "MEDIUM"
    return "LOW"


def _is_high_tier(tier: Any) -> bool:
    return str(tier or "").strip().upper() == "HIGH"


def get_trust_tier_divergence(db: Session, limit: int = 100) -> Dict[str, Any]:
    """Return registry pair counts and servers whose trust tier disagrees."""
    try:
        requested_limit = int(limit)
    except (TypeError, ValueError):
        requested_limit = 100
    requested_limit = max(0, min(requested_limit, 1000))

    rows = db.execute(select(McpServerRegistry)).scalars().all()

    pair_counts: Dict[tuple[str, str], int] = {}
    divergent_servers: List[Dict[str, Any]] = []
    divergence_count = 0

    for row in rows:
        tier = str(row.risk_tier or "unknown")
        band = _trust_band(row.trust_score)
        key = (tier, band)
        pair_counts[key] = pair_counts.get(key, 0) + 1

        high_score = band == "HIGH"
        high_tier = _is_high_tier(row.risk_tier)
        if high_score != high_tier:
            divergence_count += 1
            if len(divergent_servers) < requested_limit:
                divergent_servers.append(
                    {
                        "server_id": str(row.server_id),
                        "name": str(row.name or ""),
                        "trust_score": float(row.trust_score)
                        if row.trust_score is not None
                        else 0.0,
                        "risk_tier": tier,
                        "trust_band": band,
                    }
                )

    pairs = [
        {"risk_tier": tier, "trust_band": band, "count": count}
        for (tier, band), count in sorted(pair_counts.items())
    ]

    return {
        "total": len(rows),
        "pairs": pairs,
        "divergent_servers": divergent_servers,
        "divergence_count": divergence_count,
    }


def compute_trust_tier_divergence(
    db: Session, limit: int = 100
) -> Dict[str, Any]:
    """Alias for callers using the computation-oriented function name."""
    return get_trust_tier_divergence(db, limit)


def trust_score_tier_divergence(
    db: Session, limit: int = 100
) -> Dict[str, Any]:
    """Alias for callers using the service name."""
    return get_trust_tier_divergence(db, limit)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session() -> Session:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="matching-high",
                    name="Matching High",
                    registry_source="test",
                    risk_tier="HIGH",
                    trust_score=85.0,
                    confidence=0.99,
                    verdict="trusted",
                    last_assessed=now,
                    last_seen=now,
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="deliberately-diverging-server",
                    name="Deliberately Diverging",
                    registry_source="test",
                    risk_tier="MEDIUM",
                    trust_score=80.0,
                    confidence=0.95,
                    verdict="review",
                    last_assessed=now,
                    last_seen=now,
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="matching-medium",
                    name="Matching Medium",
                    registry_source="test",
                    risk_tier="MEDIUM",
                    trust_score=55.0,
                    confidence=0.92,
                    verdict="conditional",
                    last_assessed=now,
                    last_seen=now,
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="diverging-medium-high-tier",
                    name="Diverging Medium",
                    registry_source="test",
                    risk_tier="HIGH",
                    trust_score=60.0,
                    confidence=0.90,
                    verdict="review",
                    last_assessed=now,
                    last_seen=now,
                    scan_count=1,
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/trust-tier-divergence")
    def trust_tier_divergence_route(
        limit: int = Query(default=100, ge=0, le=1000),
    ) -> Dict[str, Any]:
        session = session_factory()
        try:
            return get_trust_tier_divergence(session, limit)
        finally:
            session.close()

    response = TestClient(local_app).get(
        "/api/registry/trust-tier-divergence", params={"limit": 100}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["pairs"]
    assert "divergence_count" in payload
    assert any(
        item["server_id"] == "deliberately-diverging-server"
        for item in payload["divergent_servers"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()