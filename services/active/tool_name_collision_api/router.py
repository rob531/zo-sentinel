"""HTTP surface for the tool-name collision atlas."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_tool_name_collision

router = APIRouter(prefix="/api/collisions", tags=["tool-name-collision"])


class CollisionRequest(BaseModel):
    server_ids: list[str] = Field(..., min_length=1)


@router.post("")
def collisions(
    request: CollisionRequest,
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return get_tool_name_collision(
            session=session,
            server_ids=request.server_ids,
            read_date=read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc