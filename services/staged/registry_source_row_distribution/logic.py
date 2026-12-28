"""logic.py -- registry source distribution data/computation layer."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


_HIGH_RISK_TIERS = {"HIGH_RISK_ISOLATED", "KNOWN_THREAT"}


def get_source_distribution(db: Session) -> Dict[str, Any]:
    """Compute server counts and trust/risk aggregates by registry source."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpServerRegistry.trust_score,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}

    for server_id, registry_source, risk_tier, trust_score in rows:
        source = registry_source if registry_source not in (None, "") else "unknown"
        group = grouped.setdefault(
            source,
            {
                "servers": set(),
                "scored": set(),
                "trust_scores": [],
                "high_risk": set(),
            },
        )

        group["servers"].add(server_id)
        if risk_tier is not None:
            group["scored"].add(server_id)
        if risk_tier in _HIGH_RISK_TIERS:
            group["high_risk"].add(server_id)
        if trust_score is not None:
            group["trust_scores"].append(float(trust_score))

    sources: list[Dict[str, Any]] = []
    for source in sorted(grouped):
        group = grouped[source]
        trust_scores = group["trust_scores"]
        average = round(sum(trust_scores) / len(trust_scores), 4) if trust_scores else None
        sources.append(
            {
                "registry_source": source,
                "servers": len(group["servers"]),
                "scored": len(group["scored"]),
                "avg_trust_score": average,
                "high_risk": len(group["high_risk"]),
            }
        )

    return {"sources": sources, "total_sources": len(sources)}


compute_source_distribution = get_source_distribution


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False)()

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                registry_source="alpha",
                risk_tier="LOW",
                trust_score=0.8,
            ),
            McpServerRegistry(
                server_id="server-2",
                registry_source="alpha",
                risk_tier="HIGH_RISK_ISOLATED",
                trust_score=0.6,
            ),
            McpServerRegistry(
                server_id="server-3",
                registry_source="beta",
                risk_tier="MEDIUM",
                trust_score=0.9,
            ),
            McpServerRegistry(
                server_id="server-4",
                registry_source="beta",
                risk_tier="KNOWN_THREAT",
                trust_score=0.5,
            ),
            McpServerRegistry(
                server_id="server-5",
                registry_source="gamma",
                risk_tier="LOW",
                trust_score=None,
            ),
            McpServerRegistry(
                server_id="server-6",
                registry_source=None,
                risk_tier="HIGH_RISK_ISOLATED",
                trust_score=0.2,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()

    @that_app.get("/api/registry/source-distribution")
    def source_distribution_route(session: Session = Depends(get_session)):
        return get_source_distribution(session)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/registry/source-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_sources"] == 4

    unknown = next(
        row for row in payload["sources"] if row["registry_source"] == "unknown"
    )
    assert unknown["servers"] == 1

    gamma = next(
        row for row in payload["sources"] if row["registry_source"] == "gamma"
    )
    assert gamma["avg_trust_score"] is None

    print("PASS")