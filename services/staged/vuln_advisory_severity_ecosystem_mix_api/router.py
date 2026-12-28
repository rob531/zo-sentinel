"""HTTP surface for vulnerability advisory severity/ecosystem mix reporting."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import advisory_mix_report

router = APIRouter(prefix="/api/vuln", tags=["vulnerability-advisories"])


class SeverityCount(BaseModel):
    severity: str
    count: int


class EcosystemCount(BaseModel):
    ecosystem: str
    count: int


class AdvisorySummary(BaseModel):
    id: int
    feed: str
    severity: str
    ecosystem: str
    package: str
    summary: str
    source_url: str
    published_at: Optional[datetime]


class AdvisoryMixResponse(BaseModel):
    generated_at: datetime
    total: int
    by_severity: list[SeverityCount]
    by_ecosystem: list[EcosystemCount]
    latest_published_at: Optional[datetime]
    latest_fetched_at: Optional[datetime]
    advisories: list[AdvisorySummary]


@router.get("/advisory-mix", response_model=AdvisoryMixResponse)
def get_advisory_mix(
    severity: Optional[str] = Query(default=None),
    ecosystem: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> AdvisoryMixResponse:
    report = advisory_mix_report(
        db,
        severity=severity,
        ecosystem=ecosystem,
        limit=limit,
    )
    return AdvisoryMixResponse(**report)


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestingSession() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id=101,
                    feed="osv",
                    summary="Critical npm advisory",
                    severity="critical",
                    ecosystem="npm",
                    package="example-critical",
                    affected_ranges=None,
                    aliases=None,
                    source_url="https://example.test/101",
                    published_at=now,
                    fetched_at=now,
                    identities=None,
                    content_hash="hash-101",
                ),
                VulnAdvisory(
                    id=102,
                    feed="osv",
                    summary="Second critical npm advisory",
                    severity="critical",
                    ecosystem="npm",
                    package="example-critical-2",
                    affected_ranges=None,
                    aliases=None,
                    source_url="https://example.test/102",
                    published_at=now,
                    fetched_at=now,
                    identities=None,
                    content_hash="hash-102",
                ),
                VulnAdvisory(
                    id=103,
                    feed="github",
                    summary="High PyPI advisory",
                    severity="high",
                    ecosystem="pypi",
                    package="example-high",
                    affected_ranges=None,
                    aliases=None,
                    source_url="https://example.test/103",
                    published_at=now,
                    fetched_at=now,
                    identities=None,
                    content_hash="hash-103",
                ),
                VulnAdvisory(
                    id=104,
                    feed="github",
                    summary="Second high PyPI advisory",
                    severity="high",
                    ecosystem="pypi",
                    package="example-high-2",
                    affected_ranges=None,
                    aliases=None,
                    source_url="https://example.test/104",
                    published_at=now,
                    fetched_at=now,
                    identities=None,
                    content_hash="hash-104",
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_session():
            yield session

        test_app.dependency_overrides[get_session] = override_session
        client = TestClient(test_app)

        response = client.get("/api/vuln/advisory-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert len(payload["by_severity"]) == 2
        assert len(payload["by_ecosystem"]) == 2

        filtered = client.get(
            "/api/vuln/advisory-mix",
            params={"severity": "critical", "ecosystem": "npm"},
        )
        assert filtered.status_code == 200
        filtered_payload = filtered.json()
        assert filtered_payload["total"] == 4
        assert len(filtered_payload["advisories"]) == 2
        assert all(
            advisory["severity"] == "critical"
            and advisory["ecosystem"] == "npm"
            for advisory in filtered_payload["advisories"]
        )

    print("PASS")