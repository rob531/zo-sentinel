from __future__ import annotations

from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


def registry_tier_axis_agreement(db: Session) -> Dict[str, object]:
    """Measure agreement between registry risk tiers and overall-risk labels."""
    rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.risk_tier,
            McpLlmAxisScore.label,
        )
        .join(
            McpLlmAxisScore,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
    ).all()

    crosstab: Dict[str, Dict[str, int]] = {}
    agreement = 0
    disagreement = 0
    scored_servers = set()

    for server_id, risk_tier, overall_label in rows:
        scored_servers.add(server_id)
        tier_key = risk_tier or "unknown"
        label_key = overall_label or "unknown"
        crosstab.setdefault(tier_key, {})
        crosstab[tier_key][label_key] = crosstab[tier_key].get(label_key, 0) + 1

        if risk_tier is not None and overall_label is not None and risk_tier == overall_label:
            agreement += 1
        else:
            disagreement += 1

    servers_scored = len(scored_servers)
    return {
        "servers_scored": servers_scored,
        "agreement": agreement,
        "disagreement": disagreement,
        "agreement_rate": (agreement / servers_scored) if servers_scored else 0.0,
        "crosstab": crosstab,
    }


def get_registry_tier_axis_agreement(db: Session) -> Dict[str, object]:
    return registry_tier_axis_agreement(db)


def tier_axis_agreement(db: Session) -> Dict[str, object]:
    return registry_tier_axis_agreement(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, class_=Session)

    db = TestingSession()
    db.add_all(
        [
            McpServerRegistry(server_id="server-1", name="one", risk_tier="low"),
            McpServerRegistry(server_id="server-2", name="two", risk_tier="medium"),
            McpServerRegistry(server_id="server-3", name="three", risk_tier="high"),
        ]
    )
    db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name="overall_risk",
                label="low",
                model_version="test",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-2",
                axis_name="overall_risk",
                label="medium",
                model_version="test",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-3",
                axis_name="overall_risk",
                label="low",
                model_version="test",
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/tier-axis-agreement")
    def read_agreement(db: Session = Depends(get_session)):
        return registry_tier_axis_agreement(db)

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/registry/tier-axis-agreement")
    payload = response.json()
    assert response.status_code == 200
    assert payload["servers_scored"] == 3
    assert payload["disagreement"] == 1
    assert 0.6 <= payload["agreement_rate"] <= 0.7
    print("PASS")