from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot
from app.rating_view import reading_listing

try:
    from .logic import first_contact_messages as _first_contact_messages
except ImportError:
    _first_contact_messages = None


router = APIRouter(
    prefix="/api/first-contact",
    tags=["first-contact-replay"],
)


class FirstContactFinding(BaseModel):
    input: str
    status: str
    detail: str


class FirstContactResponse(BaseModel):
    server_id: str
    status: str
    messages: list[dict[str, Any]]
    findings: list[FirstContactFinding]


@router.get("/{server_id}", response_model=FirstContactResponse)
def get_first_contact(
    server_id: str,
    db: Session = Depends(get_session),
) -> FirstContactResponse:
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(db, server_id, (McpHandshakeReading, McpToolListSnapshot))
    handshakes = list(
        db.scalars(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.server_id == server_id)
            .order_by(
                McpHandshakeReading.read_date,
                McpHandshakeReading.observed_at,
                McpHandshakeReading.id,
            )
        ).all()
    )
    snapshots = list(
        db.scalars(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.server_id == server_id)
            .order_by(
                McpToolListSnapshot.read_date,
                McpToolListSnapshot.observed_at,
                McpToolListSnapshot.tool_name,
                McpToolListSnapshot.id,
            )
        ).all()
    )

    messages: list[dict[str, Any]] = []
    findings: list[FirstContactFinding] = []

    for reading in handshakes:
        messages.append(
            {
                "kind": "handshake",
                "server_id": reading.server_id,
                "read_date": reading.read_date,
                "observed_at": reading.observed_at,
                "init_status": reading.init_status,
                "tools_status": reading.tools_status,
                "protocol_version": reading.protocol_version,
                "server_name": reading.server_name,
                "server_version": reading.server_version,
                "instructions": reading.instructions,
                "capabilities": reading.capabilities,
                "www_auth": reading.www_auth,
                "tool_count": reading.tool_count,
                "tools_sha256": reading.tools_sha256,
                "source": reading.source,
            }
        )
        if reading.tool_count is None:
            findings.append(
                FirstContactFinding(
                    input="tool_count",
                    status="UNKNOWN",
                    detail="The recorded handshake did not contain an anonymous tool count.",
                )
            )

    for snapshot in snapshots:
        messages.append(
            {
                "kind": "tool_list",
                "server_id": snapshot.server_id,
                "read_date": snapshot.read_date,
                "observed_at": snapshot.observed_at,
                "tool_name": snapshot.tool_name,
                "title": snapshot.title,
                "description": snapshot.description,
                "param_names": snapshot.param_names,
                "annotations": snapshot.annotations,
                "tool_sha256": snapshot.tool_sha256,
                "source": snapshot.source,
            }
        )

    if not handshakes:
        findings.append(
            FirstContactFinding(
                input="anonymous_handshake",
                status="UNKNOWN",
                detail="No first-contact handshake reading was recorded for this server.",
            )
        )
    if not snapshots:
        findings.append(
            FirstContactFinding(
                input="anonymous_tool_list",
                status="UNKNOWN",
                detail="No anonymous tool-list snapshot was recorded for this server.",
            )
        )

    messages.sort(
        key=lambda message: (
            message["read_date"] or date.min,
            message["observed_at"] or datetime.min,
            0 if message["kind"] == "handshake" else 1,
            message.get("tool_name") or "",
        )
    )

    return FirstContactResponse(
        server_id=server_id,
        status="RECORDED" if messages else "UNKNOWN",
        messages=messages,
        findings=findings,
    )


if __name__ == "__main__":
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    assert any(route.path == "/api/first-contact/{server_id}" for route in test_app.routes)
    print("PASS")