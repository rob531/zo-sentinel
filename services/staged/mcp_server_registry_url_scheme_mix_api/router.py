from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry

from .logic import url_scheme_mix

router = APIRouter(
    prefix="/api/registry/url-scheme-mix",
    tags=["mcp-server-registry"],
)


class SchemeBucket(BaseModel):
    scheme: str
    count: int
    distinct_servers: int


class UrlSchemeMixResponse(BaseModel):
    total: int
    buckets: list[SchemeBucket]
    missing_url_count: int


@router.get("", response_model=UrlSchemeMixResponse)
def get_url_scheme_mix(
    db: Session = Depends(get_session),
) -> UrlSchemeMixResponse:
    result = url_scheme_mix(db)
    return UrlSchemeMixResponse.model_validate(result)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    db = TestingSession()
    db.add_all(
        [
            McpServerRegistry(
                server_id="scheme-https",
                url="https://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="scheme-http",
                url="http://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="scheme-wss",
                url="wss://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="scheme-ws",
                url="ws://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="scheme-other",
                url="ftp://example.com/mcp",
                registry_source="test",
            ),
            McpServerRegistry(
                server_id="scheme-null",
                url=None,
                registry_source="test",
            ),
        ]
    )
    db.commit()

    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)

    def override_get_session():
        yield db

    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/registry/url-scheme-mix")
        assert response.status_code == 200
        payload = response.json()

    buckets = {bucket["scheme"]: bucket for bucket in payload["buckets"]}
    assert buckets["https"]["count"] == 1
    assert payload["missing_url_count"] == 1

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()