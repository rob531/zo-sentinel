"""router.py -- the HTTP surface for advisory ecosystem severity reporting.

Exposes `router`, injects the real Session via Depends(get_session), and
forwards aggregation to logic.py. Relative intra-service imports keep the
module valid when the service directory is promoted unchanged.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory, VulnLink

from .logic import get_ecosystem_severity_matrix as build_ecosystem_severity_matrix

router = APIRouter(prefix="/api", tags=["vulnerability-advisories"])


class SeverityEcosystemCell(BaseModel):
    severity: str
    ecosystem: str
    advisories: int
    linked_servers: int


class SeverityEcosystemTotals(BaseModel):
    advisories: int
    linked_servers: int


class TopPackage(BaseModel):
    package: str
    ecosystem: str
    severity: str
    advisories: int


class EcosystemSeverityMatrixResponse(BaseModel):
    ecosystem_filter: Optional[str]
    matrix: list[SeverityEcosystemCell]
    totals: SeverityEcosystemTotals
    top_packages: list[TopPackage]


@router.get(
    "/vuln/ecosystem-severity-matrix",
    response_model=EcosystemSeverityMatrixResponse,
)
def get_ecosystem_severity_matrix_endpoint(
    ecosystem: Optional[str] = None,
    db: Session = Depends(get_session),
) -> EcosystemSeverityMatrixResponse:
    result = build_ecosystem_severity_matrix(db, ecosystem=ecosystem)
    return EcosystemSeverityMatrixResponse(**result)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(test_engine)
    VulnLink.__table__.create(test_engine)
    TestingSession = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    with TestingSession() as seed_session:
        seed_session.add_all(
            [
                VulnAdvisory(
                    id="ADV-1",
                    feed="test",
                    source_url="https://example.test/ADV-1",
                    severity="critical",
                    ecosystem="npm",
                    package="alpha",
                ),
                VulnAdvisory(
                    id="ADV-2",
                    feed="test",
                    source_url="https://example.test/ADV-2",
                    severity="critical",
                    ecosystem="npm",
                    package="beta",
                ),
                VulnAdvisory(
                    id="ADV-3",
                    feed="test",
                    source_url="https://example.test/ADV-3",
                    severity="high",
                    ecosystem="npm",
                    package="gamma",
                ),
                VulnAdvisory(
                    id="ADV-4",
                    feed="test",
                    source_url="https://example.test/ADV-4",
                    severity="medium",
                    ecosystem="pypi",
                    package="delta",
                ),
                VulnAdvisory(
                    id="ADV-5",
                    feed="test",
                    source_url="https://example.test/ADV-5",
                    severity="high",
                    ecosystem="pypi",
                    package="epsilon",
                ),
            ]
        )
        seed_session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="ADV-1",
                    server_id="server-1",
                    match_basis="package_exact",
                    match_confidence=1.0,
                    match_value="alpha",
                ),
                VulnLink(
                    id=2,
                    advisory_id="ADV-3",
                    server_id="server-2",
                    match_basis="package_exact",
                    match_confidence=1.0,
                    match_value="gamma",
                ),
            ]
        )
        seed_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/vuln/ecosystem-severity-matrix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["totals"]["advisories"] == 5, payload
        assert any(row["severity"] == "critical" for row in payload["matrix"]), payload

    test_engine.dispose()
    print("PASS")