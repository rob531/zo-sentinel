"""HTTP surface for the tool snapshot param-names key profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_param_names_key_profile


router = APIRouter(
    prefix="/api",
    tags=["tool-snapshots"],
)


class ParamNamesKeyProfile(BaseModel):
    signature: str
    param_names: list[str]
    count: int
    server_count: int
    pct: float


class ParamNamesKeyProfileResponse(BaseModel):
    sampled: int
    profiles: list[ParamNamesKeyProfile]


@router.get(
    "/tool-snapshots/param-names-key-profile",
    response_model=ParamNamesKeyProfileResponse,
)
def get_param_names_key_profile_route(
    db: Session = Depends(get_session),
    limit: int = Query(default=5000, ge=1, le=50000),
) -> ParamNamesKeyProfileResponse:
    result = get_param_names_key_profile(db, limit)
    return ParamNamesKeyProfileResponse.model_validate(result)