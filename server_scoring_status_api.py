from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpLlmAxisScore, McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503

router = APIRouter()

class AxisScoreStatus(BaseModel):
    score_count: int
    latest_score_at: Optional[datetime]

class ServerScoringStatus(BaseModel):
    server_id: str
    name: Optional[str] = None
    unscored: bool
    last_scored_at: Optional[datetime]
    scan_count: int
    registry_source: Optional[str] = None
    axes: dict[str, AxisScoreStatus]
    overall_scored: bool
    fresh: bool

class ServerScoringStatusResponse(BaseModel):
    status: ServerScoringStatus

class UnscoredServersResponse(BaseModel):
    unscored_servers: List[ServerScoringStatus]

def _aware(ts: datetime) -> datetime:
    """Registry timestamps carry a time zone on Postgres and none on sqlite."""
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

def get_server_scoring_status(
    server_id: str,
    session: Session = Depends(get_session)
) -> ServerScoringStatus:
    server = session.query(McpServerRegistry).filter_by(server_id=server_id).first()
    if not server:
        raise HTTPException(status_code=404, detail="Server not found")

    # Get scoring status for each axis
    axis_scores = session.query(
        McpLlmAxisScore.axis_name,
        func.count(McpLlmAxisScore.id).label('score_count'),
        func.max(McpLlmAxisScore.scored_at).label('latest_score_at')
    ).filter(
        McpLlmAxisScore.server_id == server_id
    ).group_by(
        McpLlmAxisScore.axis_name
    ).all()

    axes = {
        axis_name: {
            'score_count': score_count,
            'latest_score_at': latest_score_at
        }
        for axis_name, score_count, latest_score_at in axis_scores
    }

    # last_scored_at is the newest score on any axis, however old. It is null
    # only when no dated score exists: a null beside overall_scored=true used to
    # tell readers a server scored two months ago had never been scored.
    stamps = [a['latest_score_at'] for a in axes.values() if a['latest_score_at']]
    last_scored_at = max(stamps) if stamps else None

    # Determine if server is unscored (no scores in last 7 days); unchanged.
    unscored = not (last_scored_at and last_scored_at >= datetime.utcnow() - timedelta(days=7))

    # Determine if server is fresh (scanned in last 24 hours)
    fresh = bool(server.last_scanned and _aware(server.last_scanned) >= datetime.now(timezone.utc) - timedelta(hours=24))

    # Determine if server is overall scored (at least one score in any axis)
    overall_scored = any(axis['score_count'] > 0 for axis in axes.values())

    return ServerScoringStatus(
        server_id=server.server_id,
        name=server.name,
        unscored=unscored,
        last_scored_at=last_scored_at,
        scan_count=server.scan_count or 0,
        registry_source=server.registry_source,
        axes=axes,
        overall_scored=overall_scored,
        fresh=fresh
    )

def get_unscored_servers(session: Session, limit: int) -> List[ServerScoringStatus]:
    """Servers with no score in the last 7 days, one page of them."""
    recent = select(McpLlmAxisScore.id).where(
        McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        McpLlmAxisScore.scored_at >= datetime.utcnow() - timedelta(days=7)).exists()
    ids = session.query(McpServerRegistry.server_id).filter(~recent).order_by(
        McpServerRegistry.server_id).limit(limit).all()
    return [get_server_scoring_status(server_id, session) for (server_id,) in ids]

@router.get("/servers/{server_id}/scoring-status", response_model=ServerScoringStatusResponse)
def get_scoring_status(
    server_id: str,
    session: Session = Depends(get_session)
):
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    server_id = pool_safe_canonical(session, server_id)
    status = get_server_scoring_status(server_id, session)
    return {"status": status}

@router.get("/servers/scoring-status/unscored", response_model=UnscoredServersResponse)
def get_unscored_servers_list(
    limit: int = Query(50, ge=1, le=100),
    session: Session = Depends(get_session)
):
    arm_statement_timeout(session)
    try:
        unscored_servers = get_unscored_servers(session, limit)
    except Exception as exc:
        raise timeout_as_503(exc)
    return {"unscored_servers": unscored_servers}

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models import Base

    # Setup in-memory SQLite database for testing
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    # Override the get_session dependency for testing
    app.dependency_overrides[get_session] = lambda: TestSession()

    # Create test data
    test_session = TestSession()
    test_server = McpServerRegistry(
        server_id="test_server",
        name="Test Server",
        scan_count=5,
        registry_source="test",
        last_scanned=datetime.utcnow() - timedelta(hours=2)
    )
    test_session.add(test_server)
    test_session.commit()

    # Create a test client
    client = TestClient(router)

    # Test unscored server returns fresh=False
    response = client.get("/servers/test_server/scoring-status")
    assert response.status_code == 200
    assert response.json()["status"]["fresh"] is False

    # Test unscored_only returns list with that server
    response = client.get("/servers/scoring-status/unscored")
    assert response.status_code == 200
    assert len(response.json()["unscored_servers"]) == 1
    assert response.json()["unscored_servers"][0]["server_id"] == "test_server"

    print("PASS")