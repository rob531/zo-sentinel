from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
from app.db import get_session
from app.models import McpServerRegistry
from sqlalchemy import func, select
from sqlalchemy.orm import Session
import logging

log = logging.getLogger(__name__)
router = APIRouter()

class ServerListResponse(BaseModel):
    servers: List[dict]
    next_cursor: Optional[str]
    total: int

class ServerItem(BaseModel):
    server_id: str
    name: str
    registry_source: str
    verdict: str
    risk_tier: str
    last_assessed: str

def get_servers(
    db: Session,
    cursor: Optional[str] = None,
    limit: int = 20
) -> ServerListResponse:
    if limit > 100:
        raise HTTPException(status_code=400, detail="Limit cannot exceed 100")

    query = select(McpServerRegistry)

    if cursor:
        query = query.where(McpServerRegistry.server_id > cursor)

    query = query.order_by(McpServerRegistry.server_id).limit(limit)

    result = db.execute(query)
    servers = result.scalars().all()

    shown = _shown_pool_tiers(db, servers)
    server_list = []
    for server in servers:
        held = server.server_id in shown
        tier = shown[server.server_id] if held else server.risk_tier
        server_list.append({
            "server_id": server.server_id,
            "name": server.name,
            "registry_source": server.registry_source,
            "verdict": server.verdict,
            "risk_tier": tier,
            "last_assessed": server.last_assessed.isoformat() if server.last_assessed else None,
            "tier_withheld": held and tier is None,
        })

    next_cursor = None
    if len(server_list) == limit:
        next_cursor = server_list[-1]["server_id"]

    total = db.execute(select(func.count()).select_from(McpServerRegistry)).scalar()

    return ServerListResponse(
        servers=server_list,
        next_cursor=next_cursor,
        total=total
    )

def _shown_pool_tiers(db, servers) -> dict:
    """{server_id: tier its public page shows (None = hidden)} for the held-back pool rows.

    r11-171 (2026-12-25): served_tier.registry_target leaves mcp_server_registry.risk_tier
    UNTOUCHED for the agent-payments pool, so the column holds a stale pre-recalibration tier.
    /s/{id}, /mcp, /servers/search, /verdict_summary (#18847) and /servers/ranked-by-risk
    (#18848) hide it; this unauth cursor list served it raw (prod: 60/60 sampled hidden
    servers served their registry tier, 5 CRITICAL, 21 HIGH). Same rule as those routes
    (allowlist-aware release, published tier when released). A failed lookup fails CLOSED:
    every pool row on the page is withheld, never the stored tier."""
    from served_tier import held_back
    pool = [s for s in servers if held_back(s.name, s.description, s.url)]
    if not pool:
        return {}
    try:
        from server_registry_search_api import _payments_pool_tiers
        with db.begin_nested():
            return _payments_pool_tiers(db, pool)
    except Exception:  # noqa: BLE001 -- never fall back to the stored tier
        log.warning("/servers pool tier lookup failed closed", exc_info=True)
        return dict.fromkeys(s.server_id for s in pool)


@router.get("/servers", response_model=ServerListResponse)
def list_servers(
    cursor: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    # Bugfix: db must be injected here and passed in. Previously get_servers was
    # called without db, so its `Depends(get_session)` DEFAULT (a Depends marker,
    # not a Session) was used -> db.execute(...) raised -> 500 on every /servers call.
    return get_servers(db=db, cursor=cursor, limit=limit)

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.main import app
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models import Base

    test_engine = create_engine("sqlite:///:memory:")
    TestSession = sessionmaker(bind=test_engine)
    Base.metadata.create_all(test_engine)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)

    response = client.get("/servers?limit=5")
    assert response.status_code == 200
    data = response.json()
    assert "servers" in data
    assert "next_cursor" in data
    assert len(data["servers"]) <= 5

    print("PASS")