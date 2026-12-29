"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import find_duplicate_names

router = APIRouter(prefix="/api", tags=["registry-name-duplicates"])


class DuplicateGroupResponse(BaseModel):
    name: str
    server_ids: list[str]
    registry_sources: list[str]
    risk_tiers: list[str]


class NameDuplicatesResponse(BaseModel):
    duplicate_groups: int
    rows_involved: int
    groups: list[DuplicateGroupResponse]


@router.get(
    "/registry/name-duplicates",
    response_model=NameDuplicatesResponse,
)
def get_name_duplicates(
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> NameDuplicatesResponse:
    result = find_duplicate_names(db, limit=limit)
    return NameDuplicatesResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    test_app = FastAPI()
    test_app.include_router(router)

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=test_engine)
    Base.metadata.create_all(test_engine)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="server-1",
                    name="Acme Tool",
                    registry_source="source-1",
                    url="https://example.test/one",
                    trust_score=0.9,
                    verdict="trusted",
                    confidence=0.9,
                    risk_tier="low",
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="server-2",
                    name="Acme Tool",
                    registry_source="source-2",
                    url="https://example.test/two",
                    trust_score=0.8,
                    verdict="trusted",
                    confidence=0.8,
                    risk_tier="medium",
                    scan_count=1,
                ),
                McpServerRegistry(
                    server_id="server-3",
                    name="Unique Tool",
                    registry_source="source-3",
                    url="https://example.test/three",
                    trust_score=0.7,
                    verdict="trusted",
                    confidence=0.7,
                    risk_tier="low",
                    scan_count=1,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/name-duplicates?limit=50")
        assert response.status_code == 200
        payload = response.json()
        assert payload["duplicate_groups"] == 1
        assert payload["rows_involved"] == 2
        assert len(payload["groups"]) == 1
        assert len(payload["groups"][0]["server_ids"]) == 2
        assert len(payload["groups"][0]["risk_tiers"]) == 2

    print("PASS")