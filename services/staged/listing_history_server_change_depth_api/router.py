"""HTTP surface for the listing-history server change-depth service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_change_depth

router = APIRouter(prefix="/api", tags=["listing-history"])


class ChangeDepthBucket(BaseModel):
    bucket: str
    server_count: int


class TopServer(BaseModel):
    server_id: str
    revisions: int
    changed_field_tokens: int


class ServerChangeDepthResponse(BaseModel):
    servers: int
    buckets: list[ChangeDepthBucket]
    top_servers: list[TopServer]


@router.get(
    "/listing-history/server-change-depth",
    response_model=ServerChangeDepthResponse,
)
def get_server_change_depth(
    db: Session = Depends(get_session),
) -> ServerChangeDepthResponse:
    result = server_change_depth(db)
    return ServerChangeDepthResponse(**result)