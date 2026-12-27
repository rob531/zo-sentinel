"""router.py -- the service's HTTP surface for vulnerability link match bases.

Exposes `router`, injects the real application session, and delegates the
aggregation to the relative logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

from .logic import match_basis_summary

router = APIRouter(prefix="/api/vuln-links", tags=["vuln-links"])


class MatchBasisStat(BaseModel):
    match_basis: str
    link_count: int
    avg_confidence: float
    min_confidence: float
    max_confidence: float
    low_confidence_links: int


class MatchBasisResponse(BaseModel):
    bases: list[MatchBasisStat]
    total_links: int


@router.get("/match-basis", response_model=MatchBasisResponse)
def get_match_basis(db: Session = Depends(get_session)) -> MatchBasisResponse:
    summary = match_basis_summary(db)
    return MatchBasisResponse(**summary)


if __name__ == "__main__":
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
    VulnLink.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    seed_session = TestSession()
    seed_session.add_all(
        [
            VulnLink(
                advisory_id=1,
                server_id=1,
                match_basis="cve",
                match_value="CVE-2024-0001",
                match_confidence=0.9,
            ),
            VulnLink(
                advisory_id=2,
                server_id=1,
                match_basis="cve",
                match_value="CVE-2024-0002",
                match_confidence=0.4,
            ),
            VulnLink(
                advisory_id=3,
                server_id=2,
                match_basis="package",
                match_value="example-package",
                match_confidence=0.8,
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/vuln-links/match-basis")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_links"] == 3
        bases = {item["match_basis"]: item for item in payload["bases"]}
        assert bases["cve"]["link_count"] == 2
        assert bases["cve"]["low_confidence_links"] == 1

    print("PASS")