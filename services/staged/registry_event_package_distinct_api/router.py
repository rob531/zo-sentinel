"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import package_distinct_summary

router = APIRouter(prefix="/api", tags=["registry-events"])


class TopPackageResponse(BaseModel):
    package: str
    count: int


class EcosystemSummaryResponse(BaseModel):
    ecosystem: str
    events: int
    distinct_packages: int
    distinct_servers: int
    unpackaged_events: int
    top_packages: list[TopPackageResponse]


class PackageDistinctResponse(BaseModel):
    ecosystems: list[EcosystemSummaryResponse]
    total_events: int


@router.get(
    "/registry-events/package-distinct",
    response_model=PackageDistinctResponse,
)
def get_package_distinct(
    limit: int = 50,
    ecosystem: str | None = None,
    db: Session = Depends(get_session),
) -> PackageDistinctResponse:
    summary = package_distinct_summary(
        db,
        limit=limit,
        ecosystem=ecosystem,
    )
    return PackageDistinctResponse(**summary)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpRegistryEvent

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    id=1,
                    registry_name="npm-registry",
                    version="1.0.0",
                    ecosystem="npm",
                    package="alpha",
                    server_id="server-a",
                ),
                McpRegistryEvent(
                    id=2,
                    registry_name="npm-registry",
                    version="1.1.0",
                    ecosystem="npm",
                    package="alpha",
                    server_id="server-a",
                ),
                McpRegistryEvent(
                    id=3,
                    registry_name="npm-registry",
                    version="2.0.0",
                    ecosystem="npm",
                    package="beta",
                    server_id="server-b",
                ),
                McpRegistryEvent(
                    id=4,
                    registry_name="npm-registry",
                    version="2.1.0",
                    ecosystem="npm",
                    package=None,
                    server_id="server-b",
                ),
                McpRegistryEvent(
                    id=5,
                    registry_name="pypi-registry",
                    version="0.9.0",
                    ecosystem="pypi",
                    package="gamma",
                    server_id="server-c",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    with TestClient(test_app) as client:
        response = client.get("/api/registry-events/package-distinct")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_events"] == 5, payload
        npm = next(
            item for item in payload["ecosystems"] if item["ecosystem"] == "npm"
        )
        assert npm["unpackaged_events"] == 1, payload
        assert npm["distinct_packages"] == 2, payload

    print("PASS")