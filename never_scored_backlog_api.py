from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, McpLlmAxisScore
from app.read_surface_guard import arm_statement_timeout, timeout_as_503

router = APIRouter()

class ServerInfo(BaseModel):
    server_id: str
    name: Optional[str] = None
    first_seen: Optional[datetime] = None
    registry_source: Optional[str] = None
    days_pending: Optional[int] = None

class NeverScoredResponse(BaseModel):
    servers: List[ServerInfo]
    has_more: bool
    as_of: str

def _aware(ts: datetime) -> datetime:
    """Registry timestamps carry a time zone on Postgres and none on sqlite."""
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

# The registry's first product-side observation (min(last_seen) on prod, measured
# 2026-12-25: 2026-06-24T19:37:50Z), floored to the day. first_seen is copied from
# the upstream source on ingest: a GitHub repo's created_at, an MCP-registry
# publish date. A first_seen before this epoch is that upstream date, not the day
# the server joined the backlog, so it cannot say how long the server has waited.
# 3,694 never-scored rows carried one on 2026-12-25 (mcp_registry 3,688, github 6)
# and, sorted oldest first, they filled pages 1..37 with 184..3085 days pending. Such a
# row now reports days_pending=null (unknown); first_seen still passes through.
REGISTRY_EPOCH = datetime(2026, 6, 24, tzinfo=timezone.utc)


def _days_pending(first_seen: Optional[datetime], now: datetime) -> Optional[int]:
    if first_seen is None:
        return None
    fs = _aware(first_seen)
    if fs < REGISTRY_EPOCH:
        return None
    return (now - fs).days


def get_never_scored_servers(db: Session, limit: int, offset: int = 0) -> List[ServerInfo]:
    """Servers present in registry but absent from scores, oldest first, one page at a time."""
    scored = select(McpLlmAxisScore.id).where(
        McpLlmAxisScore.server_id == McpServerRegistry.server_id).exists()
    rows = db.query(McpServerRegistry.server_id, McpServerRegistry.name, McpServerRegistry.first_seen,
                    McpServerRegistry.registry_source).filter(~scored).order_by(
        McpServerRegistry.first_seen.asc(), McpServerRegistry.server_id).offset(offset).limit(limit).all()
    now = datetime.now(timezone.utc)
    return [
        ServerInfo(
            server_id=r.server_id,
            name=r.name,
            first_seen=r.first_seen,
            registry_source=r.registry_source,
            days_pending=_days_pending(r.first_seen, now),
        )
        for r in rows
    ]

@router.get("/servers/never-scored", response_model=NeverScoredResponse)
def never_scored_backlog(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0, le=10000),
                         db: Session = Depends(get_session)) -> NeverScoredResponse:
    """One page of the backlog. It carries no total: counting the backlog is a background job."""
    arm_statement_timeout(db)
    try:
        servers = get_never_scored_servers(db, limit + 1, offset)
    except Exception as exc:
        raise timeout_as_503(exc)
    return NeverScoredResponse(
        servers=servers[:limit],
        has_more=len(servers) > limit,
        as_of=datetime.utcnow().isoformat(),
    )

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import Base, get_session
    from app.models import McpServerRegistry, McpLlmAxisScore
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Setup in-memory test database
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    # Override dependency for testing
    app.dependency_overrides[get_session] = lambda: TestSession()

    # Create test app
    test_app = FastAPI()
    test_app.include_router(router)

    # Seed test data
    with TestSession() as session:
        # Add a server that hasn't been scored
        unscored_server = McpServerRegistry(
            server_id="test_server_1",
            name="Test Server 1",
            first_seen=datetime.utcnow() - timedelta(days=5),
            registry_source="test_source",
        )
        session.add(unscored_server)
        session.commit()

    # Test the endpoint
    client = TestClient(test_app)
    response = client.get("/servers/never-scored")
    assert response.status_code == 200
    data = response.json()
    assert len(data["servers"]) > 0
    assert data["has_more"] is False
    print("PASS")