from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_param_count_profile

router = APIRouter(prefix="/api", tags=["tool-snapshots"])


class ParamCountBucket(BaseModel):
    bucket: str
    snapshot_count: int
    server_count: int
    tool_count: int


class TopTool(BaseModel):
    tool_name: str
    param_count: int
    server_count: int


class ParamCountProfileResponse(BaseModel):
    days: int
    total_snapshots: int
    buckets: list[ParamCountBucket]
    top_tools: list[TopTool]


@router.get(
    "/tool-snapshots/param-count-profile",
    response_model=ParamCountProfileResponse,
)
def get_param_count_profile_response(
    days: int = Query(..., ge=1),
    db: Session = Depends(get_session),
) -> ParamCountProfileResponse:
    profile = get_param_count_profile(db, days)
    return ParamCountProfileResponse.model_validate(profile)