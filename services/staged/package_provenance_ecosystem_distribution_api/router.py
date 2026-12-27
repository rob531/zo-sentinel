"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting. The endpoint injects the application
Session and delegates the provenance aggregation to the service logic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance

from .logic import ecosystem_distribution


router = APIRouter(prefix="/api", tags=["provenance"])


class EcosystemDistributionItem(BaseModel):
    ecosystem: str
    rows: int
    servers: int
    packages: int


class EcosystemDistributionResponse(BaseModel):
    total_rows: int
    ecosystems: list[EcosystemDistributionItem]


@router.get(
    "/provenance/ecosystem-distribution",
    response_model=EcosystemDistributionResponse,
)
def get_ecosystem_distribution(
    db: Session = Depends(get_session),
) -> EcosystemDistributionResponse:
    return EcosystemDistributionResponse(**ecosystem_distribution(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    McpPackageProvenance.__table__.create(test_engine)

    test_db = TestingSession()
    try:
        test_db.add_all(
            [
                McpPackageProvenance(
                    server_id="server-1",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-2",
                    ecosystem="npm",
                    package="beta",
                    package_version="1.0.0",
                    attestation="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-2",
                    ecosystem="npm",
                    package="gamma",
                    package_version="1.0.0",
                    attestation="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-3",
                    ecosystem="npm",
                    package="alpha",
                    package_version="1.0.0",
                    attestation="test",
                    checked_at=datetime.now(timezone.utc),
                ),
                McpPackageProvenance(
                    server_id="server-4",
                    ecosystem="pypi",
                    package="delta",
                    package_version="1.0.0",
                    attestation="test",
                    checked_at=datetime.now(timezone.utc),
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: test_db

        response = TestClient(test_app).get(
            "/api/provenance/ecosystem-distribution"
        )
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["ecosystems"]) == 2
        npm = next(item for item in payload["ecosystems"] if item["ecosystem"] == "npm")
        assert npm["servers"] == 3
        print("PASS")
    finally:
        test_db.close()
        test_engine.dispose()