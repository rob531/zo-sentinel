from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_name_inventory

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ServerNameInventoryQuery(BaseModel):
    limit: int = Field(default=100, ge=1, le=500)
    prefix: str | None = Field(default=None, max_length=200)


class ServerNameInventoryItem(BaseModel):
    server_name: str
    readings: int
    servers: int
    last_seen: datetime | None = None


class ServerNameInventoryResponse(BaseModel):
    total_rows: int
    distinct_names: int
    items: list[ServerNameInventoryItem]


@router.get("/server-names", response_model=ServerNameInventoryResponse)
def get_server_name_inventory(
    query: Annotated[ServerNameInventoryQuery, Query()],
    db: Session = Depends(get_session),
) -> ServerNameInventoryResponse:
    return ServerNameInventoryResponse(
        **server_name_inventory(
            db,
            limit=query.limit,
            prefix=query.prefix,
        )
    )