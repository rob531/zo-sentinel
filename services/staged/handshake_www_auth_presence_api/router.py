"""Read-only API for MCP handshake authentication-challenge presence."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import __doc__ as _logic_docstring

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class WwwAuthPresenceResponse(BaseModel):
    total: int
    present: int
    absent: int
    absent_ratio: float
    sample_values: list[str]


@router.get(
    "/www-auth-presence",
    response_model=WwwAuthPresenceResponse,
)
def get_www_auth_presence(
    limit: int = Query(default=10),
    db: Session = Depends(get_session),
) -> WwwAuthPresenceResponse:
    limit = max(1, min(50, limit))
    present_condition = (
        func.trim(func.coalesce(McpHandshakeReading.www_auth, "")) != ""
    )

    total = db.scalar(select(func.count()).select_from(McpHandshakeReading)) or 0
    present = (
        db.scalar(
            select(func.count())
            .select_from(McpHandshakeReading)
            .where(present_condition)
        )
        or 0
    )
    absent = total - present
    absent_ratio = absent / total if total else 0.0

    sample_values = list(
        db.scalars(
            select(McpHandshakeReading.www_auth)
            .where(present_condition)
            .order_by(
                McpHandshakeReading.observed_at.desc(),
                McpHandshakeReading.id.desc(),
            )
            .limit(limit)
        )
    )

    return WwwAuthPresenceResponse(
        total=total,
        present=present,
        absent=absent,
        absent_ratio=absent_ratio,
        sample_values=sample_values,
    )


def _run_self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine)
    McpHandshakeReading.__table__.create(engine)

    observed_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with TestingSession() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=date(2025, 1, 1),
                    server_id="server-1",
                    observed_at=observed_at,
                    www_auth='Bearer realm="mcp"',
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=date(2025, 1, 1),
                    server_id="server-2",
                    observed_at=observed_at,
                    www_auth="Basic realm=mcp",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=date(2025, 1, 1),
                    server_id="server-3",
                    observed_at=observed_at,
                    www_auth="",
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=date(2025, 1, 1),
                    server_id="server-4",
                    observed_at=observed_at,
                    www_auth=None,
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    async def request() -> tuple[int, bytes]:
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/handshake/www-auth-presence",
            "raw_path": b"/api/handshake/www-auth-presence",
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        await test_app(scope, receive, send)

        status = next(
            message["status"]
            for message in messages
            if message["type"] == "http.response.start"
        )
        body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return status, body

    status, body = asyncio.run(request())
    payload = json.loads(body)

    assert status == 200
    assert payload["total"] == 4
    assert payload["present"] == 2
    assert payload["absent"] == 2
    assert 0 <= payload["absent_ratio"] <= 1
    assert isinstance(payload["sample_values"], list)
    assert all(isinstance(value, str) for value in payload["sample_values"])

    print("PASS")


if __name__ == "__main__":
    _run_self_test()