"""HTTP surface for the vulnerability advisory ecosystem severity matrix."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import ecosystem_severity_matrix

router = APIRouter(
    prefix="/api",
    tags=["vuln-advisories"],
)


class EcosystemSeverityCounts(BaseModel):
    ecosystem: str
    total: int
    feeds: int
    severity_counts: dict[str, int]


class EcosystemSeverityMatrixResponse(BaseModel):
    total_advisories: int
    ecosystems: list[EcosystemSeverityCounts]
    generated_at: datetime


@router.get(
    "/vuln-advisories/ecosystem-severity-matrix",
    response_model=EcosystemSeverityMatrixResponse,
)
def get_ecosystem_severity_matrix(
    db: Session = Depends(get_session),
) -> EcosystemSeverityMatrixResponse:
    result = ecosystem_severity_matrix(db)
    return EcosystemSeverityMatrixResponse(**result)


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
    VulnAdvisory.__table__.create(test_engine)
    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    with TestingSessionLocal() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="feed-a",
                    summary="Advisory one",
                    severity="high",
                    ecosystem="python",
                    source_url="https://example.test/advisories/1",
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=2,
                    feed="feed-b",
                    summary="Advisory two",
                    severity="low",
                    ecosystem="python",
                    source_url="https://example.test/advisories/2",
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=3,
                    feed="feed-a",
                    summary="Advisory three",
                    severity="medium",
                    ecosystem="python",
                    source_url="https://example.test/advisories/3",
                    fetched_at=now,
                ),
                VulnAdvisory(
                    id=4,
                    feed="feed-c",
                    summary="Advisory four",
                    severity="high",
                    ecosystem="javascript",
                    source_url="https://example.test/advisories/4",
                    fetched_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/vuln-advisories/ecosystem-severity-matrix"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_advisories"] == 4
    assert len(payload["ecosystems"]) == 2
    assert any(
        ecosystem["total"] == 3
        and sum(ecosystem["severity_counts"].values()) == 3
        for ecosystem in payload["ecosystems"]
    )
    print("PASS")