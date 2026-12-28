"""HTTP surface for vulnerability-link match-confidence statistics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry, VulnLink

from .logic import get_match_confidence_summary

router = APIRouter(prefix="/api/vuln/links", tags=["vuln"])


class MatchConfidenceFilters(BaseModel):
    basis: Optional[str] = Field(default=None, min_length=1, max_length=100)
    min_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class BasisConfidence(BaseModel):
    match_basis: str
    count: int
    avg_confidence: float


class MatchConfidenceResponse(BaseModel):
    total: int
    bands: dict[str, int]
    by_basis: list[BasisConfidence]
    servers_with_links: int
    null_count: int


@router.get("/match-confidence", response_model=MatchConfidenceResponse)
def get_match_confidence(
    filters: MatchConfidenceFilters = Depends(),
    db: Session = Depends(get_session),
) -> MatchConfidenceResponse:
    return get_match_confidence_summary(
        db,
        basis=filters.basis,
        min_confidence=filters.min_confidence,
    )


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
    McpServerRegistry.__table__.create(test_engine)
    VulnLink.__table__.create(test_engine)

    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="server-1"),
                McpServerRegistry(server_id="server-2"),
                McpServerRegistry(server_id="server-3"),
            ]
        )
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                VulnLink(
                    id=1,
                    advisory_id="ADV-1",
                    server_id="server-1",
                    match_basis="exact",
                    match_value="CVE-1",
                    match_confidence=0.95,
                    linked_at=now,
                ),
                VulnLink(
                    id=2,
                    advisory_id="ADV-2",
                    server_id="server-2",
                    match_basis="exact",
                    match_value="CVE-2",
                    match_confidence=0.85,
                    linked_at=now,
                ),
                VulnLink(
                    id=3,
                    advisory_id="ADV-3",
                    server_id="server-1",
                    match_basis="semantic",
                    match_value="CVE-3",
                    match_confidence=0.70,
                    linked_at=now,
                ),
                VulnLink(
                    id=4,
                    advisory_id="ADV-4",
                    server_id="server-2",
                    match_basis="semantic",
                    match_value="CVE-4",
                    match_confidence=0.50,
                    linked_at=now,
                ),
                VulnLink(
                    id=5,
                    advisory_id="ADV-5",
                    server_id="server-3",
                    match_basis="exact",
                    match_value="CVE-5",
                    match_confidence=0.30,
                    linked_at=now,
                ),
                VulnLink(
                    id=6,
                    advisory_id="ADV-6",
                    server_id="server-3",
                    match_basis="semantic",
                    match_value="CVE-6",
                    match_confidence=0.20,
                    linked_at=now,
                ),
            ]
        )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/links/match-confidence")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 6
        assert payload["bands"]["high"] == 2
        assert payload["bands"]["medium"] == 2
        assert payload["bands"]["low"] == 2
        assert payload["servers_with_links"] == 3
        assert len(payload["by_basis"]) == 2
        assert payload["null_count"] == 0

    print("PASS")