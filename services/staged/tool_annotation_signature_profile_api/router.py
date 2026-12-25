from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import annotation_profile

router = APIRouter(
    prefix="/api",
    tags=["tool-annotation-signature-profile"],
)


class ServerAnnotationProfile(BaseModel):
    server_id: str
    tool_count: int
    read_only_hints: int
    destructive_hints: int
    open_world_hints: int
    with_params: int


class AnnotationProfileTotals(BaseModel):
    servers: int
    tools: int
    destructive_tools: int


class AnnotationProfileResponse(BaseModel):
    servers: list[ServerAnnotationProfile]
    totals: AnnotationProfileTotals
    servers_with_destructive: list[str]


@router.get(
    "/tools/annotation-profile",
    response_model=AnnotationProfileResponse,
)
def get_annotation_profile(
    db: Session = Depends(get_session),
) -> AnnotationProfileResponse:
    return AnnotationProfileResponse.model_validate(annotation_profile(db))