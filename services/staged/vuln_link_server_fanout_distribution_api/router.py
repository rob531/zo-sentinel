"""HTTP surface for the vuln-link server fanout distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

from .logic import server_fanout_distribution


router = APIRouter(prefix="/api", tags=["vuln-links"])


class HistogramBucket(BaseModel):
    bucket: str
    count: int


class TopServer(BaseModel):
    server_id: str
    link_count: int
    distinct_advisories: int
    bases: dict[str, int]


class ServerFanoutResponse(BaseModel):
    min_links: int
    total_links: int
    distinct_servers: int
    histogram: list[HistogramBucket]
    top_servers: list[TopServer]


@router.get(
    "/vuln-links/server-fanout",
    response_model=ServerFanoutResponse,
)
def get_server_fanout_distribution(
    min_links: int = Query(1, ge=0),
    db: Session = Depends(get_session),
) -> ServerFanoutResponse:
    result = server_fanout_distribution(db, min_links=min_links)
    return ServerFanoutResponse(**result)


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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    test_db.add_all(
        [
            VulnLink(
                id=1,
                advisory_id="advisory-1",
                server_id="server-1",
                match_basis="package",
                match_confidence=0.95,
                match_value="package-1",
            ),
            VulnLink(
                id=2,
                advisory_id="advisory-2",
                server_id="server-1",
                match_basis="package",
                match_confidence=0.90,
                match_value="package-1",
            ),
            VulnLink(
                id=3,
                advisory_id="advisory-1",
                server_id="server-2",
                match_basis="repository",
                match_confidence=0.85,
                match_value="repository-1",
            ),
            VulnLink(
                id=4,
                advisory_id="advisory-3",
                server_id="server-3",
                match_basis="package",
                match_confidence=0.95,
                match_value="package-3",
            ),
            VulnLink(
                id=5,
                advisory_id="advisory-4",
                server_id="server-3",
                match_basis="package",
                match_confidence=0.92,
                match_value="package-3",
            ),
            VulnLink(
                id=6,
                advisory_id="advisory-5",
                server_id="server-3",
                match_basis="repository",
                match_confidence=0.88,
                match_value="repository-3",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/vuln-links/server-fanout?min_links=1")
        assert response.status_code == 200
        payload = response.json()
        assert payload["distinct_servers"] == 3
        assert payload["top_servers"][0]["link_count"] == 3

    test_db.close()
    test_engine.dispose()
    print("PASS")