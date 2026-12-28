"""HTTP surface for the MCP handshake WWW-Authenticate readings API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import get_www_auth_summary

router = APIRouter(prefix="/api/handshake", tags=["mcp-handshake"])


class WwwAuthCount(BaseModel):
    value: str
    count: int


class StatusCount(BaseModel):
    status: str
    count: int


class WwwAuthSummaryResponse(BaseModel):
    total_readings: int
    with_www_auth: int
    without_www_auth: int
    top_www_auth: list[WwwAuthCount]
    challenged_status_mix: list[StatusCount]


@router.get(
    "/www-auth",
    response_model=WwwAuthSummaryResponse,
    summary="Summarize MCP handshake WWW-Authenticate challenges",
)
def get_www_auth(
    db: Session = Depends(get_session),
) -> WwwAuthSummaryResponse:
    return WwwAuthSummaryResponse(**get_www_auth_summary(db))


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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=datetime.now(timezone.utc),
                    server_id=101,
                    www_auth='Bearer realm="mcp"',
                    init_status="succeeded",
                    tools_status="succeeded",
                    tool_count=3,
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=datetime.now(timezone.utc),
                    server_id=102,
                    www_auth="Basic realm=\"mcp\"",
                    init_status="failed",
                    tools_status="not_reached",
                    tool_count=0,
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=datetime.now(timezone.utc),
                    server_id=103,
                    www_auth=None,
                    init_status="succeeded",
                    tools_status="succeeded",
                    tool_count=5,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/www-auth")
        assert response.status_code == 200
        payload = response.json()
        assert payload["with_www_auth"] == 2
        assert payload["total_readings"] == 3

    print("PASS")