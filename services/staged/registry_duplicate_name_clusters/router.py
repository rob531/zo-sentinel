"""HTTP surface for duplicate-name detection in the server registry."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import duplicate_name_clusters

router = APIRouter(prefix="/api", tags=["registry"])


class DuplicateNameClusterResponse(BaseModel):
    name_key: str
    cluster_size: int
    server_ids: list[str]
    registry_sources: list[str]
    risk_tiers: list[str]
    spans_multiple_tiers: bool


class DuplicateNameClustersResponse(BaseModel):
    total_registry_rows: int
    duplicate_clusters: list[DuplicateNameClusterResponse]
    affected_servers: int
    largest_cluster_size: int


@router.get(
    "/reports/registry/duplicate-name-clusters",
    response_model=DuplicateNameClustersResponse,
)
def get_duplicate_name_clusters(
    db: Session = Depends(get_session),
) -> DuplicateNameClustersResponse:
    result = duplicate_name_clusters(db)
    return DuplicateNameClustersResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                name="Acme Tool",
                registry_source="github",
                url="https://example.test/acme-1",
                risk_tier="low",
            ),
            McpServerRegistry(
                server_id="server-2",
                name=" acme tool ",
                registry_source="npm",
                url="https://example.test/acme-2",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="server-3",
                name="Unique One",
                registry_source="github",
                url="https://example.test/unique-1",
                risk_tier="medium",
            ),
            McpServerRegistry(
                server_id="server-4",
                name="Unique Two",
                registry_source="npm",
                url="https://example.test/unique-2",
                risk_tier="low",
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    response = TestClient(test_app).get(
        "/api/reports/registry/duplicate-name-clusters"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["duplicate_clusters"]) == 1
    assert payload["duplicate_clusters"][0]["cluster_size"] == 2
    assert payload["affected_servers"] == 2
    assert payload["largest_cluster_size"] == 2
    print("PASS")