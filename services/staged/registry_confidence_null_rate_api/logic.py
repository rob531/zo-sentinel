"""logic.py -- the service's data/computation layer (one concern, one file).

Computes confidence null/zero rates and mean confidence for the MCP server
registry using the real application database and ORM models.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def compute_confidence_null_rate(db: Session) -> Dict[str, Any]:
    """Return confidence coverage and mean confidence grouped by risk tier."""
    null_confidence = case(
        (
            or_(
                McpServerRegistry.confidence.is_(None),
                McpServerRegistry.confidence == 0,
            ),
            1,
        ),
        else_=0,
    )

    rows = db.execute(
        select(
            McpServerRegistry.risk_tier,
            func.count(),
            func.sum(null_confidence),
            func.avg(McpServerRegistry.confidence),
        )
        .group_by(McpServerRegistry.risk_tier)
    ).all()

    tiers: List[Dict[str, Any]] = []
    servers_total = 0
    total_null_confidence = 0

    for risk_tier, servers, nulls, mean_confidence in rows:
        tier = risk_tier or "unknown"
        servers = int(servers or 0)
        nulls = int(nulls or 0)

        tiers.append(
            {
                "risk_tier": tier,
                "servers": servers,
                "null_confidence": nulls,
                "null_rate": nulls / servers if servers else 0.0,
                "mean_confidence": (
                    float(mean_confidence) if mean_confidence is not None else None
                ),
            }
        )
        servers_total += servers
        total_null_confidence += nulls

    tiers.sort(key=lambda item: item["risk_tier"])

    return {
        "servers_total": servers_total,
        "tiers": tiers,
        "overall_null_rate": (
            total_null_confidence / servers_total if servers_total else 0.0
        ),
    }


def get_confidence_null_rate(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the registry confidence summary."""
    return compute_confidence_null_rate(db)


def confidence_null_rate(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the registry confidence summary."""
    return compute_confidence_null_rate(db)


def get_registry_confidence_null_rate(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for the registry confidence summary."""
    return compute_confidence_null_rate(db)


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
    McpServerRegistry.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestingSession()

    db.add_all(
        [
            McpServerRegistry(
                server_id="confidence-test-1",
                risk_tier="critical",
                confidence=0.8,
                verdict="verified",
                registry_source="test",
                last_assessed=None,
            ),
            McpServerRegistry(
                server_id="confidence-test-2",
                risk_tier="critical",
                confidence=None,
                verdict="unknown",
                registry_source="test",
                last_assessed=None,
            ),
            McpServerRegistry(
                server_id="confidence-test-3",
                risk_tier="standard",
                confidence=0.6,
                verdict="verified",
                registry_source="test",
                last_assessed=None,
            ),
            McpServerRegistry(
                server_id="confidence-test-4",
                risk_tier="standard",
                confidence=0.4,
                verdict="verified",
                registry_source="test",
                last_assessed=None,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/registry/confidence-null-rate")
    def confidence_null_rate_endpoint(
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return compute_confidence_null_rate(session)

    that_app.dependency_overrides[get_session] = lambda: db

    response = TestClient(that_app).get("/api/registry/confidence-null-rate")
    assert response.status_code == 200
    payload = response.json()
    assert payload["servers_total"] == 4
    critical = next(tier for tier in payload["tiers"] if tier["risk_tier"] == "critical")
    assert critical["null_rate"] == 0.5
    assert critical["mean_confidence"] == 0.8
    print("PASS")