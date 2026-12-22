from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from sqlalchemy import and_, or_
from sqlalchemy.exc import OperationalError
from app.db import get_session
from app.read_surface_guard import arm_statement_timeout, is_statement_timeout
from app.models import McpServerRegistry
from served_tier import held_back

router = APIRouter()

MAX_LIMIT = 100


class ServerSearchResult(BaseModel):
    # Mirrors McpServerRegistry: every column but the key is nullable, and
    # last_assessed is a datetime. Declaring them str made the response fail
    # validation (HTTP 500) as soon as one assessed or part-filled row matched.
    server_id: str
    name: Optional[str] = None
    registry_source: Optional[str] = None
    url: Optional[str] = None
    description: Optional[str] = None
    risk_tier: Optional[str] = None
    last_assessed: Optional[datetime] = None

class ServerSearchResponse(BaseModel):
    results: List[ServerSearchResult]
    count: int

@router.get("/servers/search", response_model=ServerSearchResponse)
def search_servers(
    name: Optional[str] = Query(None),
    registry_source: Optional[str] = Query(None),
    risk_tier: Optional[str] = Query(None),
    limit: int = Query(10),
    db_session=Depends(get_session),
    q: Optional[str] = Query(None, description="Alias for name"),
):
    # Direct (non-HTTP) callers that omit q get the Query default object, not None.
    name = name or (q if isinstance(q, str) else None)
    limit = max(1, min(limit, MAX_LIMIT))

    query = db_session.query(McpServerRegistry)

    if name:
        query = query.filter(McpServerRegistry.name.ilike(f"%{name}%"))

    if registry_source:
        query = query.filter(McpServerRegistry.registry_source == registry_source)

    if risk_tier:
        query = query.filter(McpServerRegistry.risk_tier == risk_tier)

    # Bound the filtered read. A leading-wildcard ILIKE(%name%) cannot use a btree
    # index, so a rare/no-match term seq-scans the full 600k+ registry before the
    # LIMIT can short-circuit it -- the WEBUI-NIGHTLY-08c2083e worker-blocking class.
    # SET LOCAL statement_timeout -> the DB cancels a runaway query (fast honest 503,
    # no worker pin); no-op on sqlite (dev/CI). Root cure (trigram index) is HELD.
    arm_statement_timeout(db_session)
    try:
        results = query.limit(limit).all()
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status_code=503,
                detail=("search exceeded the read budget -- this name filter is too "
                        "slow to serve right now; narrow it and retry"),
            ) from e
        raise

    # Agent-payments servers (x402, AP2, UCP) are under recalibration: their tier is
    # hidden on every public surface, so it must not be readable here either, nor
    # inferable from which rows a risk_tier filter returns.
    held = {s.server_id for s in results if held_back(s.name, s.description, s.url)}
    if risk_tier:
        results = [s for s in results if s.server_id not in held]

    return {
        "results": [
            {
                "server_id": server.server_id,
                "name": server.name,
                "registry_source": server.registry_source,
                "url": server.url,
                "description": server.description,
                "risk_tier": None if server.server_id in held else server.risk_tier,
                "last_assessed": server.last_assessed
            } for server in results
        ],
        "count": len(results)
    }

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import Base, engine
    from app.models import McpServerRegistry
    from sqlalchemy.orm import sessionmaker

    # Setup test database
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Override dependency for testing
    app.dependency_overrides[get_session] = lambda: SessionLocal()

    # Create test data
    test_servers = [
        McpServerRegistry(
            server_id="1",
            name="Test Server 1",
            registry_source="source1",
            url="http://test1.com",
            description="Test description 1",
            risk_tier="low",
            last_assessed="2023-01-01"
        ),
        McpServerRegistry(
            server_id="2",
            name="Test Server 2",
            registry_source="source2",
            url="http://test2.com",
            description="Test description 2",
            risk_tier="medium",
            last_assessed="2023-01-02"
        ),
        McpServerRegistry(
            server_id="3",
            name="Partial Match Server",
            registry_source="source1",
            url="http://partial.com",
            description="Partial match description",
            risk_tier="high",
            last_assessed="2023-01-03"
        )
    ]

    # Add test data to session
    session = SessionLocal()
    session.add_all(test_servers)
    session.commit()

    # Create test client
    client = TestClient(app)

    # Test name filter
    response = client.get("/servers/search?name=Test")
    assert len(response.json()["results"]) == 2
    assert all("Test Server" in server["name"] for server in response.json()["results"])

    # Test partial name match
    response = client.get("/servers/search?name=Partial")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["name"] == "Partial Match Server"

    # Test registry_source filter
    response = client.get("/servers/search?registry_source=source1")
    assert len(response.json()["results"]) == 2
    assert all(server["registry_source"] == "source1" for server in response.json()["results"])

    # Test risk_tier filter
    response = client.get("/servers/search?risk_tier=medium")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["risk_tier"] == "medium"

    # Test limit
    response = client.get("/servers/search?limit=1")
    assert len(response.json()["results"]) == 1

    # Test all filters combined
    response = client.get("/servers/search?name=Test&registry_source=source1&risk_tier=low")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["name"] == "Test Server 1"

    print("PASS")