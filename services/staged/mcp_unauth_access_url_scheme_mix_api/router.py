"""router.py -- read-only URL-scheme mix report for unauthenticated MCP access."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import url_scheme_mix

router = APIRouter(prefix="/api", tags=["mcp-unauth-access"])


class SchemeCount(BaseModel):
    scheme: str
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class EndpointRows(BaseModel):
    server_ids: list[str]
    count: int


class UrlSchemeMixResponse(BaseModel):
    total_rows: int
    by_scheme: list[SchemeCount]
    by_source: list[SourceCount]
    insecure_scheme_rows: EndpointRows
    local_endpoint_rows: EndpointRows
    generated_at: datetime | str


@router.get(
    "/unauth-access/url-scheme-mix",
    response_model=UrlSchemeMixResponse,
)
def get_url_scheme_mix(
    db: Session = Depends(get_session),
) -> UrlSchemeMixResponse:
    return UrlSchemeMixResponse(**url_scheme_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpUnauthAccess

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    seed_rows = [
        McpUnauthAccess(
            server_id="server-http-public",
            url="http://example.com/mcp",
            unauth_access=True,
            source="probe",
        ),
        McpUnauthAccess(
            server_id="server-http-local",
            url="http://localhost:3000/mcp",
            unauth_access=True,
            source="probe",
        ),
        McpUnauthAccess(
            server_id="server-https-public",
            url="https://example.com/mcp",
            unauth_access=False,
            source="registry",
        ),
        McpUnauthAccess(
            server_id="server-ws-public",
            url="ws://example.com/mcp",
            unauth_access=True,
            source="probe",
        ),
        McpUnauthAccess(
            server_id="server-ws-local",
            url="ws://127.0.0.1:8765/mcp",
            unauth_access=True,
            source="probe",
        ),
    ]

    with TestSession() as session:
        session.add_all(seed_rows)
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestSession()

    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/url-scheme-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == len(seed_rows)
        assert payload["local_endpoint_rows"]["count"] == 2
        assert payload["insecure_scheme_rows"]["count"] == 4

    print("PASS")