"""HTTP surface for declared MCP tool parameter-name profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_names_profile

router = APIRouter(prefix="/api/tools", tags=["tools"])


class ParamProfile(BaseModel):
    param: str
    tool_count: int
    server_count: int
    sample_tools: list[str]


class ParamNamesProfileResponse(BaseModel):
    total_params: int
    params: list[ParamProfile]


@router.get(
    "/param-names-profile",
    response_model=ParamNamesProfileResponse,
)
def get_param_names_profile(
    db: Session = Depends(get_session),
) -> ParamNamesProfileResponse:
    profiles = param_names_profile(db)
    return ParamNamesProfileResponse(
        total_params=len(profiles),
        params=profiles,
    )