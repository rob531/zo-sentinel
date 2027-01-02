"""HTTP surface for URL scheme analysis across registered MCP servers."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_url_scheme_mix

router = APIRouter(prefix="/api", tags=["servers"])


class SchemeBucket(BaseModel):
    scheme: str
    count: int
    share: float


class RegistrySourceBreakdown(BaseModel):
    registry_source: str
    count: int
    insecure_http: int


class ServerUrlSchemeMixResponse(BaseModel):
    total_servers: int
    buckets: list[SchemeBucket]
    insecure_http_servers: int
    missing_url_servers: int
    by_registry_source: list[RegistrySourceBreakdown]


@router.get(
    "/servers/url-schemes",
    response_model=ServerUrlSchemeMixResponse,
)
def get_server_url_scheme_mix(
    db: Session = Depends(get_session),
) -> ServerUrlSchemeMixResponse:
    return ServerUrlSchemeMixResponse(**server_url_scheme_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="https-1",
                    url="https://example.com/one",
                    registry_source="test",
                    risk_tier=None,
                ),
                McpServerRegistry(
                    server_id="https-2",
                    url="https://example.com/two",
                    registry_source="test",
                    risk_tier=None,
                ),
                McpServerRegistry(
                    server_id="http-1",
                    url="http://example.com/insecure",
                    registry_source="test",
                    risk_tier=None,
                ),
                McpServerRegistry(
                    server_id="npm-1",
                    url="npm://example/package",
                    registry_source="test",
                    risk_tier=None,
                ),
                McpServerRegistry(
                    server_id="missing-1",
                    url=None,
                    registry_source="test",
                    risk_tier=None,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with test_session_factory() as db:
            yield db

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    response = TestClient(application).get("/api/servers/url-schemes")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_servers"] == 5
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["scheme"] == "https"
    ) == 2
    assert payload["insecure_http_servers"] == 1
    assert payload["missing_url_servers"] == 1
    print("PASS")