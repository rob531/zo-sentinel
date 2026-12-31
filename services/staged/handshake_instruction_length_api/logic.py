"""Instruction-length computation over the real handshake-reading data layer."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def instruction_length(db: Session, server_id: str) -> Dict[str, Any]:
    """Return the latest handshake instruction metrics for one server."""
    reading = db.execute(
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(
            McpHandshakeReading.observed_at.desc(),
            McpHandshakeReading.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()

    if reading is None:
        return {
            "server_id": server_id,
            "instruction_chars": 0,
            "bucket": "<=500",
            "tool_count": None,
            "protocol_version": None,
            "observed_at": None,
        }

    instruction_chars = len(reading.instructions or "")
    if instruction_chars <= 500:
        bucket = "<=500"
    elif instruction_chars <= 2000:
        bucket = "<=2000"
    elif instruction_chars <= 8000:
        bucket = "<=8000"
    else:
        bucket = ">8000"

    return {
        "server_id": server_id,
        "instruction_chars": instruction_chars,
        "bucket": bucket,
        "tool_count": reading.tool_count,
        "protocol_version": reading.protocol_version,
        "observed_at": reading.observed_at,
    }


get_instruction_length = instruction_length
instruction_length_for_server = instruction_length


if __name__ == "__main__":
    import asyncio
    import json
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-a",
                    instructions="a" * 400,
                    tool_count=3,
                    protocol_version="2024-11-05",
                    observed_at=datetime(2025, 1, 1, 12, 0, 0),
                    read_date=datetime(2025, 1, 1).date(),
                ),
                McpHandshakeReading(
                    server_id="server-b",
                    instructions="b" * 1200,
                    tool_count=7,
                    protocol_version="2025-03-26",
                    observed_at=datetime(2025, 1, 2, 12, 0, 0),
                    read_date=datetime(2025, 1, 2).date(),
                ),
                McpHandshakeReading(
                    server_id="server-c",
                    instructions="c" * 9000,
                    tool_count=11,
                    protocol_version="2025-06-18",
                    observed_at=datetime(2025, 1, 3, 12, 0, 0),
                    read_date=datetime(2025, 1, 3).date(),
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    @that_app.get("/api/handshake/instruction-length")
    def local_instruction_length(
        server_id: str,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return instruction_length(db, server_id)

    def override_get_session():
        with session_factory() as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    async def run_self_test() -> None:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/handshake/instruction-length",
            "raw_path": b"/api/handshake/instruction-length",
            "query_string": b"server_id=server-a",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        await that_app(scope, receive, send)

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
        payload = json.loads(body)

        assert status == 200
        assert payload["server_id"] == "server-a"
        assert payload["instruction_chars"] == 400
        assert payload["bucket"] == "<=500"
        assert payload["tool_count"] == 3
        assert payload["protocol_version"] == "2024-11-05"

    asyncio.run(run_self_test())
    print("PASS")