"""HTTP surface for tool snapshot tool-name ranking."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_name_top

router = APIRouter(
    prefix="/api/tool-snapshot",
    tags=["tool-snapshot"],
)


class ToolNameTopItem(BaseModel):
    tool_name: str
    count: int
    server_count: int


class ToolNameTopResponse(BaseModel):
    total_rows: int
    tools: list[ToolNameTopItem]


@router.get("/tool-name-top", response_model=ToolNameTopResponse)
def get_tool_name_top(
    limit: int = Query(default=20, ge=1),
    db: Session = Depends(get_session),
) -> ToolNameTopResponse:
    result = tool_name_top(db, limit)

    if isinstance(result, dict):
        total_rows = int(result.get("total_rows", 0))
        tools = result.get("tools", [])
    else:
        total_rows = sum(int(item[1]) for item in result)
        tools = result

    normalized = []
    for item in tools:
        if isinstance(item, dict):
            normalized.append(
                ToolNameTopItem(
                    tool_name=str(item["tool_name"]),
                    count=int(item["count"]),
                    server_count=int(item["server_count"]),
                )
            )
        else:
            normalized.append(
                ToolNameTopItem(
                    tool_name=str(item[0]),
                    count=int(item[1]),
                    server_count=int(item[2]),
                )
            )

    return ToolNameTopResponse(total_rows=total_rows, tools=normalized)