"""HTTP surface for duplicate tool-hash detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import duplicate_hash_summary

router = APIRouter(prefix="/api/tools", tags=["tool-snapshot-duplicate-hash-api"])


class DuplicateHash(BaseModel):
    tool_sha256: str
    occurrences: int
    servers: list[str]
    tools: list[str]


class DuplicateHashResponse(BaseModel):
    duplicate_count: int
    duplicate_hashes: list[DuplicateHash]


@router.get("/duplicate-hash", response_model=DuplicateHashResponse)
def get_duplicate_hashes(
    db: Session = Depends(get_session),
) -> DuplicateHashResponse:
    return DuplicateHashResponse(**duplicate_hash_summary(db))


if __name__ == "__main__":
    import asyncio
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    McpToolListSnapshot.__table__.create(engine)

    observed_at = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=observed_at,
                    tool_name="tool-a",
                    tool_sha256="duplicate-hash",
                    observed_at=observed_at,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    read_date=observed_at,
                    tool_name="tool-b",
                    tool_sha256="duplicate-hash",
                    observed_at=observed_at,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-c",
                    read_date=observed_at,
                    tool_name="tool-c",
                    tool_sha256="unique-hash-c",
                    observed_at=observed_at,
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-d",
                    read_date=observed_at,
                    tool_name="tool-d",
                    tool_sha256="unique-hash-d",
                    observed_at=observed_at,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    async def request_duplicate_hashes() -> tuple[int, bytes]:
        status_code = 500
        body = b""
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/tools/duplicate-hash",
            "raw_path": b"/api/tools/duplicate-hash",
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            nonlocal status_code, body
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body":
                body += message.get("body", b"")

        await test_app(scope, receive, send)
        return status_code, body

    status, response_body = asyncio.run(request_duplicate_hashes())
    assert status == 200

    import json

    payload = json.loads(response_body)
    assert payload["duplicate_count"] == 1
    assert payload["duplicate_hashes"][0]["occurrences"] == 2
    print("PASS")