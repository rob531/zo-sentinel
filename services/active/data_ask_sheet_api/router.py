"""HTTP surface for the data ask sheet service."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

from .logic import get_ask_sheet

router = APIRouter(prefix="/api/asks", tags=["asks"])


@router.get("/{server_id}")
def read_ask_sheet(
    server_id: str,
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    return get_ask_sheet(db, server_id)


if __name__ == "__main__":
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: None

    route = next(
        route
        for route in test_app.routes
        if getattr(route, "path", None) == "/api/asks/{server_id}"
    )
    assert route.methods is not None and "GET" in route.methods
    assert McpHandshakeReading.__tablename__ == "mcp_handshake_readings"
    assert McpToolListSnapshot.__tablename__ == "mcp_tool_list_snapshots"
    print("PASS")