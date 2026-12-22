from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.db import get_session
from app.models import McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503
from typing import Dict

router = APIRouter()

def get_risk_tier_summary(db: Session) -> Dict[str, int]:
    """
    Aggregates risk tier counts across all MCP servers by grouping by risk_tier
    and counting servers in each tier. risk_tier is a column of the server
    registry, so the count is per registered server.
    """
    arm_statement_timeout(db)
    try:
        rows = db.query(McpServerRegistry.risk_tier, func.count()).group_by(
            McpServerRegistry.risk_tier).all()
    except Exception as exc:
        raise timeout_as_503(exc)
    summary: Dict[str, int] = {}
    for tier, count in rows:
        key = tier or "unassessed"
        summary[key] = summary.get(key, 0) + count
    return summary

@router.get("/risk_tier_summary", response_model=Dict[str, int])
def risk_tier_summary(db: Session = Depends(get_session)) -> Dict[str, int]:
    return get_risk_tier_summary(db)

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import get_session
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Override the session for testing
    test_engine = create_engine("sqlite:///:memory:")
    TestSession = sessionmaker(bind=test_engine)
    app.dependency_overrides[get_session] = lambda: TestSession()

    # Create test data
    from app.models import McpServerRegistry
    test_session = TestSession()
    test_session.add_all([
        McpServerRegistry(server_id="1", risk_tier="TRUSTED_GENERAL"),
        McpServerRegistry(server_id="2", risk_tier="TRUSTED_GENERAL"),
        McpServerRegistry(server_id="3", risk_tier="HIGH_RISK_ISOLATED"),
        McpServerRegistry(server_id="4", risk_tier="HIGH_RISK_ISOLATED"),
        McpServerRegistry(server_id="5", risk_tier="HIGH_RISK_ISOLATED"),
    ])
    test_session.commit()

    client = TestClient(app)
    response = client.get("/risk_tier_summary")
    assert response.status_code == 200
    result = response.json()
    assert "TRUSTED_GENERAL" in result and isinstance(result["TRUSTED_GENERAL"], int)
    assert "HIGH_RISK_ISOLATED" in result and isinstance(result["HIGH_RISK_ISOLATED"], int)
    print("PASS")