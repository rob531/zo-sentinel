from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import Dict, List
from app.db import get_session
from app.models import McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503
from pydantic import BaseModel

router = APIRouter()

class RiskTierCounts(BaseModel):
    source: str
    tier_counts: Dict[str, int]

@router.get("/report/risk-tiers-by-source", response_model=List[RiskTierCounts])
def get_risk_tiers_by_source(db: Session = Depends(get_session)):
    arm_statement_timeout(db)
    try:
        rows = db.query(McpServerRegistry.registry_source, McpServerRegistry.risk_tier,
                        func.count()).group_by(McpServerRegistry.registry_source,
                                               McpServerRegistry.risk_tier).all()
    except Exception as exc:
        raise timeout_as_503(exc)
    by_source: Dict[str, Dict[str, int]] = {}
    for source, tier, count in rows:
        tiers = by_source.setdefault(source or "unknown", {})
        key = tier or "unassessed"
        tiers[key] = tiers.get(key, 0) + count
    return [RiskTierCounts(source=s, tier_counts=t) for s, t in by_source.items()]

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import Base, engine
    from app.models import McpServerRegistry
    from sqlalchemy.orm import Session

    # Override the database session for testing
    test_engine = engine
    Base.metadata.create_all(test_engine)
    app.dependency_overrides[get_session] = lambda: Session(test_engine)

    # Seed test data
    with Session(test_engine) as session:
        session.add_all([
            McpServerRegistry(
                server_id="s1",
                registry_source="source1",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s2",
                registry_source="source1",
                risk_tier="medium"
            ),
            McpServerRegistry(
                server_id="s3",
                registry_source="source1",
                risk_tier="high"
            ),
            McpServerRegistry(
                server_id="s4",
                registry_source="source2",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s5",
                registry_source="source2",
                risk_tier="low"
            ),
            McpServerRegistry(
                server_id="s6",
                registry_source="source2",
                risk_tier="medium"
            ),
        ])
        session.commit()

    # Test the endpoint
    client = TestClient(app)
    response = client.get("/report/risk-tiers-by-source")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2

    source1 = next(item for item in data if item["source"] == "source1")
    assert source1["tier_counts"] == {"low": 1, "medium": 1, "high": 1}

    source2 = next(item for item in data if item["source"] == "source2")
    assert source2["tier_counts"] == {"low": 2, "medium": 1}

    print("PASS")