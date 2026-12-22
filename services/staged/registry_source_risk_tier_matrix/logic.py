"""logic.py -- the service's data/computation layer for the registry source matrix.

Reads the authoritative application registry through the real SQLAlchemy model
and computes the risk-tier distribution for each registry source.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def source_risk_tier_matrix(db: Session) -> Dict[str, object]:
    """Return per-source risk-tier counts and the number of unclassified rows.

    Rows with a null registry source or risk tier are excluded from the
    per-source distribution and counted as unclassified.
    """
    rows = db.execute(
        select(
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            func.count(),
        )
        .where(
            McpServerRegistry.registry_source.is_not(None),
            McpServerRegistry.risk_tier.is_not(None),
        )
        .group_by(
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
    ).all()

    by_source: Dict[str, Dict[str, int]] = {}
    for registry_source, risk_tier, count in rows:
        source = str(registry_source)
        tier = str(risk_tier)
        by_source.setdefault(source, {})[tier] = int(count)

    unclassified = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry).where(
                or_(
                    McpServerRegistry.registry_source.is_(None),
                    McpServerRegistry.risk_tier.is_(None),
                )
            )
        ).scalar_one()
    )

    sources: List[Dict[str, object]] = []
    for registry_source in sorted(by_source):
        tiers = by_source[registry_source]
        total = sum(tiers.values())
        dominant_tier: Optional[str] = None
        if tiers:
            dominant_tier = sorted(tiers, key=lambda tier: (-tiers[tier], tier))[0]
        sources.append(
            {
                "registry_source": registry_source,
                "total": total,
                "tiers": tiers,
                "dominant_tier": dominant_tier,
            }
        )

    return {"sources": sources, "unclassified": unclassified}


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
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="source-a",
                    registry_source="source_a",
                    risk_tier="high",
                    verdict="blocked",
                    trust_score=20,
                ),
                McpServerRegistry(
                    server_id="source-b",
                    registry_source="source_b",
                    risk_tier="low",
                    verdict="allowed",
                    trust_score=90,
                ),
                McpServerRegistry(
                    server_id="source-c",
                    registry_source="source_c",
                    risk_tier="medium",
                    verdict="review",
                    trust_score=60,
                ),
                McpServerRegistry(
                    server_id="source-d",
                    registry_source="source_a",
                    risk_tier=None,
                    verdict="unknown",
                    trust_score=None,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/source-risk-tier-matrix")
    def matrix(db: Session = Depends(get_session)):
        return source_risk_tier_matrix(db)

    response = TestClient(test_app).get("/source-risk-tier-matrix")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["sources"]) == 3
    assert payload["sources"][0]["tiers"]["high"] == 1
    assert payload["unclassified"] == 1
    print("PASS")