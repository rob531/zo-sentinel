"""HTTP surface for MCP tool snapshot parameter-name statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_param_name_counts

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["mcp-tool-list-snapshot-params"],
)


class ParamCount(BaseModel):
    param: str
    tools: int


class ParamNamesResponse(BaseModel):
    tools_with_params: int
    distinct_params: int
    params: list[ParamCount]


@router.get("/param-names", response_model=ParamNamesResponse)
def get_param_names(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=200),
) -> ParamNamesResponse:
    result = get_param_name_counts(db, limit)
    if isinstance(result, dict):
        return ParamNamesResponse(**result)
    if isinstance(result, tuple) and len(result) == 3:
        tools_with_params, distinct_params, params = result
        return ParamNamesResponse(
            tools_with_params=tools_with_params,
            distinct_params=distinct_params,
            params=params,
        )
    raise ValueError("Invalid parameter-name statistics result")