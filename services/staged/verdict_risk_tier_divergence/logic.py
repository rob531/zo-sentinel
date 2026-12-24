"""Computation for the verdict/risk-tier divergence registry report."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


class VerdictRiskTierPair(BaseModel):
    verdict: Optional[str]
    risk_tier: Optional[str]
    count: int
    sources: int


class VerdictRiskTierDivergenceSample(BaseModel):
    server_id: str
    name: Optional[str]
    verdict: Optional[str]
    risk_tier: Optional[str]
    registry_source: Optional[str]


class VerdictRiskTierDivergenceResponse(BaseModel):
    generated_at: str
    total_rows: int
    divergent_rows: int
    divergence_pct: float
    pairs: List[VerdictRiskTierPair]
    samples: List[VerdictRiskTierDivergenceSample]


def _divergence_condition():
    return and_(
        McpServerRegistry.verdict.is_not(None),
        McpServerRegistry.risk_tier.is_not(None),
        func.lower(func.coalesce(McpServerRegistry.verdict, "")).not_in(
            [
                func.lower(func.coalesce(McpServerRegistry.risk_tier, "")),
                "trusted",
            ]
        ),
        McpServerRegistry.verdict != McpServerRegistry.risk_tier,
    )


def verdict_risk_tier_divergence(db: Session) -> Dict:
    """Build the divergence report from the real registry table."""
    total_rows = int(
        db.execute(
            select(func.count()).select_from(McpServerRegistry)
        ).scalar_one()
    )

    pair_rows = db.execute(
        select(
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            func.count().label("count"),
            func.count(func.distinct(McpServerRegistry.registry_source)).label("sources"),
        )
        .group_by(McpServerRegistry.verdict, McpServerRegistry.risk_tier)
    ).all()

    divergent_rows = int(
        db.execute(
            select(func.count())
            .select_from(McpServerRegistry)
            .where(_divergence_condition())
        ).scalar_one()
    )

    sample_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.verdict,
            McpServerRegistry.risk_tier,
            McpServerRegistry.registry_source,
        )
        .where(_divergence_condition())
        .limit(25)
    ).all()

    pairs = [
        {
            "verdict": verdict,
            "risk_tier": risk_tier,
            "count": int(count),
            "sources": int(sources),
        }
        for verdict, risk_tier, count, sources in pair_rows
    ]

    samples = [
        {
            "server_id": server_id,
            "name": name,
            "verdict": verdict,
            "risk_tier": risk_tier,
            "registry_source": registry_source,
        }
        for server_id, name, verdict, risk_tier, registry_source in sample_rows
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_rows": total_rows,
        "divergent_rows": divergent_rows,
        "divergence_pct": (
            float(divergent_rows) / float(total_rows) * 100.0
            if total_rows
            else 0.0
        ),
        "pairs": pairs,
        "samples": samples,
    }


def get_verdict_risk_tier_divergence(db: Session) -> Dict:
    """Compatibility alias for the report function."""
    return verdict_risk_tier_divergence(db)


def build_verdict_risk_tier_divergence(db: Session) -> Dict:
    """Compatibility alias for the report function."""
    return verdict_risk_tier_divergence(db)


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
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="match-1",
                    name="Match 1",
                    verdict="high",
                    risk_tier="high",
                    registry_source="one",
                ),
                McpServerRegistry(
                    server_id="match-2",
                    name="Match 2",
                    verdict="high",
                    risk_tier="high",
                    registry_source="two",
                ),
                McpServerRegistry(
                    server_id="divergent-1",
                    name="Divergent 1",
                    verdict="legacy",
                    risk_tier="high",
                    registry_source="one",
                ),
                McpServerRegistry(
                    server_id="divergent-2",
                    name="Divergent 2",
                    verdict="legacy",
                    risk_tier="high",
                    registry_source="two",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/verdict-tier-divergence")
    def divergence_endpoint(db: Session = Depends(get_session)):
        return verdict_risk_tier_divergence(db)

    response = TestClient(test_app).get("/api/registry/verdict-tier-divergence")
    assert response.status_code == 200
    payload = response.json()
    assert payload["divergent_rows"] == 2
    assert any(
        pair["verdict"] == "legacy" and pair["risk_tier"] == "high"
        for pair in payload["pairs"]
    )
    datetime.fromisoformat(payload["generated_at"])
    print("PASS")