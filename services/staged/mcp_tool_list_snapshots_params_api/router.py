from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_usage_distribution

router = APIRouter(
    prefix="/api/mcp/tools",
    tags=["mcp-tools"],
)


class ParamUsageResponse(BaseModel):
    param: str
    occurrences: int
    tools: int
    servers: int
    last_observed_at: datetime | None = None


class ParamUsageListResponse(BaseModel):
    params: list[ParamUsageResponse]
    total_params: int
    total_snapshots: int


@router.get(
    "/param-usage",
    response_model=ParamUsageListResponse,
)
def get_param_usage(
    db: Session = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=500),
    min_occurrences: int = Query(default=1, ge=1),
) -> ParamUsageListResponse:
    distribution = param_usage_distribution(db)

    params = [
        ParamUsageResponse(**item)
        for item in distribution.get("params", [])
        if item.get("occurrences", 0) >= min_occurrences
    ]
    params.sort(key=lambda item: (-item.occurrences, item.param))
    params = params[:limit]

    return ParamUsageListResponse(
        params=params,
        total_params=len(params),
        total_snapshots=distribution.get("total_snapshots", 0),
    )