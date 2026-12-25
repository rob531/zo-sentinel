"""HTTP surface for tool snapshot namespace prefix analytics."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import tool_name_prefix_counts

router = APIRouter(prefix="/api", tags=["tool-snapshots"])


class ToolNamePrefix(BaseModel):
    prefix: str
    observations: int
    servers: int


class ToolNamePrefixResponse(BaseModel):
    prefixes: list[ToolNamePrefix]
    total_observations: int


@router.get(
    "/tool-snapshots/tool-name-prefix",
    response_model=ToolNamePrefixResponse,
)
def get_tool_name_prefixes(
    limit: int = Query(25, ge=1),
    db: Session = Depends(get_session),
) -> ToolNamePrefixResponse:
    result = tool_name_prefix_counts(db, limit=limit)
    return ToolNamePrefixResponse(**result)