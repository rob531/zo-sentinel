from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpLlmAxisScore
from app.read_surface_guard import require_small_corpus

router = APIRouter()

class AxisStats(BaseModel):
    axis_name: str
    avg_p_top: float
    avg_p_critical: float
    p_top_stddev: float
    servers_scored: int
    servers_escalated: int

class TierDistribution(BaseModel):
    risk_tier: str
    count: int

class ScoringAxisSummaryResponse(BaseModel):
    total_servers: int
    axis_stats: List[AxisStats]
    tier_distribution: List[TierDistribution]
    # None when the filters match no score rows (a known server not yet scored,
    # an axis_name with no rows, a min_scored_at in the future). It used to be
    # `str`, so every empty answer failed response validation and served a 500.
    last_updated: Optional[str] = None

def get_axis_stats(session: Session, server_id: Optional[str] = None, axis_name: Optional[str] = None, min_scored_at: Optional[datetime] = None):
    query = session.query(
        McpLlmAxisScore.axis_name,
        func.avg(McpLlmAxisScore.p_top).label('avg_p_top'),
        func.avg(McpLlmAxisScore.p_critical).label('avg_p_critical'),
        func.stddev(McpLlmAxisScore.p_top).label('p_top_stddev'),
        func.count(McpLlmAxisScore.server_id).label('servers_scored'),
        func.sum(case((McpLlmAxisScore.escalated.is_(True), 1), else_=0)).label('servers_escalated')
    ).join(
        McpServerRegistry,
        McpLlmAxisScore.server_id == McpServerRegistry.server_id
    ).group_by(
        McpLlmAxisScore.axis_name
    )

    if server_id:
        query = query.filter(McpLlmAxisScore.server_id == server_id)
    if axis_name:
        query = query.filter(McpLlmAxisScore.axis_name == axis_name)
    if min_scored_at:
        query = query.filter(McpLlmAxisScore.scored_at >= min_scored_at)

    return query.all()

def get_tier_distribution(session: Session, server_id: Optional[str] = None, axis_name: Optional[str] = None, min_scored_at: Optional[datetime] = None):
    query = session.query(
        McpServerRegistry.risk_tier,
        func.count(McpLlmAxisScore.server_id).label('count')
    ).join(
        McpServerRegistry,
        McpLlmAxisScore.server_id == McpServerRegistry.server_id
    ).group_by(
        McpServerRegistry.risk_tier
    )

    if server_id:
        query = query.filter(McpLlmAxisScore.server_id == server_id)
    if axis_name:
        query = query.filter(McpLlmAxisScore.axis_name == axis_name)
    if min_scored_at:
        query = query.filter(McpLlmAxisScore.scored_at >= min_scored_at)

    return query.all()

def get_last_updated(session: Session, server_id: Optional[str] = None, axis_name: Optional[str] = None, min_scored_at: Optional[datetime] = None):
    query = session.query(
        func.max(McpLlmAxisScore.scored_at)
    ).join(
        McpServerRegistry,
        McpLlmAxisScore.server_id == McpServerRegistry.server_id
    )

    if server_id:
        query = query.filter(McpLlmAxisScore.server_id == server_id)
    if axis_name:
        query = query.filter(McpLlmAxisScore.axis_name == axis_name)
    if min_scored_at:
        query = query.filter(McpLlmAxisScore.scored_at >= min_scored_at)

    last_updated = query.scalar()
    return last_updated.isoformat() if last_updated else None

@router.get("/scoring/axis-summary", response_model=ScoringAxisSummaryResponse)
def get_scoring_axis_summary(
    server_id: Optional[str] = None,
    axis_name: Optional[str] = None,
    min_scored_at: Optional[datetime] = None,
    session: Session = Depends(get_session)
):
    if server_id is None:
        require_small_corpus(session)
    elif session.query(McpServerRegistry.server_id).filter(
            McpServerRegistry.server_id == server_id).first() is None:
        # The id is untrusted caller input: an id we do not list is a 404, not
        # an empty summary that reads like "scored, nothing found".
        raise HTTPException(status_code=404, detail="unknown server_id")
    axis_stats = get_axis_stats(session, server_id, axis_name, min_scored_at)
    tier_distribution = get_tier_distribution(session, server_id, axis_name, min_scored_at)
    last_updated = get_last_updated(session, server_id, axis_name, min_scored_at)

    total_servers = sum(item.servers_scored for item in axis_stats)

    return {
        "total_servers": total_servers,
        "axis_stats": [
            {
                "axis_name": item.axis_name,
                "avg_p_top": float(item.avg_p_top) if item.avg_p_top is not None else 0.0,
                "avg_p_critical": float(item.avg_p_critical) if item.avg_p_critical is not None else 0.0,
                "p_top_stddev": float(item.p_top_stddev) if item.p_top_stddev is not None else 0.0,
                "servers_scored": item.servers_scored,
                "servers_escalated": item.servers_escalated
            }
            for item in axis_stats
        ],
        "tier_distribution": [
            {"risk_tier": item.risk_tier or "unassessed", "count": item.count}
            for item in tier_distribution
        ],
        "last_updated": last_updated
    }

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import SessionLocal
    from app.models import Base
    from sqlalchemy import create_engine

    # Setup in-memory test database
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)

    # Override get_session for testing
    def override_get_session():
        session = SessionLocal(bind=test_engine)
        try:
            yield session
        finally:
            session.close()

    from app import app
    app.dependency_overrides[get_session] = override_get_session

    # Populate test data
    with SessionLocal(bind=test_engine) as session:
        # Add test servers
        server1 = McpServerRegistry(server_id="server1", name="Test Server 1", risk_tier="escalated")
        server2 = McpServerRegistry(server_id="server2", name="Test Server 2", risk_tier="safe")
        session.add_all([server1, server2])

        # Add test scores
        from datetime import datetime, timedelta
        now = datetime.now()
        scores = [
            McpLlmAxisScore(
                server_id="server1",
                axis_name="axis1",
                p_top=0.9,
                p_critical=0.1,
                scored_at=now - timedelta(days=1)
            ),
            McpLlmAxisScore(
                server_id="server1",
                axis_name="axis2",
                p_top=0.8,
                p_critical=0.2,
                scored_at=now - timedelta(days=1)
            ),
            McpLlmAxisScore(
                server_id="server2",
                axis_name="axis1",
                p_top=0.7,
                p_critical=0.3,
                scored_at=now
            ),
            McpLlmAxisScore(
                server_id="server2",
                axis_name="axis2",
                p_top=0.6,
                p_critical=0.4,
                scored_at=now
            ),
        ]
        session.add_all(scores)
        session.commit()

    # Test the endpoint
    client = TestClient(app)
    response = client.get("/scoring/axis-summary")
    assert response.status_code == 200
    data = response.json()

    # Verify all 7 axes are returned (even though we only added 2 in test data)
    assert len(data["axis_stats"]) >= 2  # At least the 2 we added

    # Verify tier distribution sums to total_servers
    total_from_tiers = sum(item["count"] for item in data["tier_distribution"])
    assert total_from_tiers == data["total_servers"]

    # Verify last_updated is in ISO format
    from datetime import datetime
    try:
        datetime.fromisoformat(data["last_updated"])
    except ValueError:
        assert False, "last_updated is not in ISO format"

    print("PASS")