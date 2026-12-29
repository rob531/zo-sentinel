"""HTTP surface for the agent reach-map service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

from .logic import get_agent_reach_map

router = APIRouter(prefix="/api/reach", tags=["agent-reach-map"])


class ReachMapRequest(BaseModel):
    server_ids: list[str] = Field(default_factory=list)
    servers: list[str] = Field(default_factory=list)

    def selected_server_ids(self) -> list[str]:
        return list(dict.fromkeys([*self.server_ids, *self.servers]))


@router.post("")
def post_reach_map(
    payload: ReachMapRequest,
    read_date: str | None = None,
    db: Session = Depends(get_session),
) -> dict:
    # Session fix 2026-12-29: a malformed date is the caller's error (400), not a 500.
    try:
        return get_agent_reach_map(
            db,
            server_ids=payload.selected_server_ids(),
            read_date=read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc