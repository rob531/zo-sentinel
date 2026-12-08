"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_name_collisions

router = APIRouter(prefix="/api", tags=["registry_name_collision"])


class Member(BaseModel):
    server_id: str
    name: str
    risk_tier: str | None = None
    verdict: str | None = None
    last_scanned: str | None = None


class Group(BaseModel):
    name_key: str
    server_count: int
    distinct_tiers: int
    tiers: list[str]
    members: list[Member]


class NameCollisionsResponse(BaseModel):
    total_groups: int
    groups: list[Group]
    limit: int
    offset: int
    meta: dict[str, str] = Field(
        default_factory=lambda: {
            "disclaimer": "risk labels are 'automated heuristic estimations', 'not statements of fact', not a security audit or advice."
        }
    )


@router.get(
    "/registry/name-collisions",
    response_model=NameCollisionsResponse,
    summary="Detect registry name collisions",
)
def name_collisions_endpoint(
    limit: int = Query(50, ge=1),
    offset: int = Query(0, ge=0),
    tier: str | None = Query(None),
    db: Session = Depends(get_session),
) -> NameCollisionsResponse:
    data = get_name_collisions(db, limit=limit, offset=offset, tier=tier)
    return NameCollisionsResponse(**data)


# --------------------------------------------------------------------------- #
# __main__ self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Import the real model and base
    from app.models import McpServerRegistry, Base  # type: ignore

    # In‑memory SQLite engine (static pool for thread safety)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    # Seed data
    sess = TestSession()
    sess.add_all(
        [
            McpServerRegistry(
                server_id="srv-1",
                name="GitHub MCP",
                risk_tier="HIGH",
                verdict=None,
                last_scanned=None,
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="GitHub MCP",
                risk_tier="LOW",
                verdict=None,
                last_scanned=None,
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Unique Server",
                risk_tier="MEDIUM",
                verdict=None,
                last_scanned=None,
            ),
        ]
    )
    sess.commit()

    # Build FastAPI app with dependency override
    app = FastAPI()
    app.include_router(router)

    def get_test_session() -> Session:  # pragma: no cover
        try:
            yield sess
        finally:
            pass

    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    resp = client.get("/api/registry/name-collisions?limit=10&offset=0")
    if resp.status_code != 200:
        print(f"FAIL: unexpected status {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    payload = resp.json()
    try:
        assert payload["total_groups"] == 1
        group = payload["groups"][0]
        assert group["server_count"] == 2
        assert len(group["members"]) == 2
        assert group["distinct_tiers"] == 2
        # Ensure the unique server is not present
        member_ids = {m["server_id"] for m in group["members"]}
        assert "srv-3" not in member_ids
    except AssertionError:
        print("FAIL: response validation failed", file=sys.stderr)
        sys.exit(1)

    print("PASS")