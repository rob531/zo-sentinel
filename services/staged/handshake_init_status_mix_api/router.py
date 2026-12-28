"""HTTP surface for the handshake initialization-status mix service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import init_status_mix

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ServerStatusMix(BaseModel):
    server_id: str
    mix: dict[str, int]


class InitStatusMixResponse(BaseModel):
    days: int
    overall: dict[str, int]
    servers: list[ServerStatusMix]


@router.get("/init-status-mix", response_model=InitStatusMixResponse)
def get_init_status_mix(
    days: int = Query(default=7, ge=1),
    db: Session = Depends(get_session),
) -> InitStatusMixResponse:
    result = init_status_mix(db, days)
    return InitStatusMixResponse(
        days=result["days"],
        overall=result["overall"],
        servers=[
            ServerStatusMix(server_id=server["server_id"], mix=server["mix"])
            for server in result["servers"]
        ],
    )