"""HTTP surface for the handshake capabilities shape service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import capabilities_shape

router = APIRouter(prefix="/api", tags=["handshake"])


class TopLevelKeyCount(BaseModel):
    key: str
    count: int


class CommonKeySet(BaseModel):
    keys: list[str]
    count: int


class CapabilitiesShapeResponse(BaseModel):
    total: int
    with_capabilities: int
    without_capabilities: int
    top_level_key_counts: list[TopLevelKeyCount]
    common_key_sets: list[CommonKeySet]
    tools_advertised_no_tool_count: int


@router.get(
    "/handshake/capabilities-shape",
    response_model=CapabilitiesShapeResponse,
)
def get_capabilities_shape(
    db: Session = Depends(get_session),
) -> CapabilitiesShapeResponse:
    return CapabilitiesShapeResponse(**capabilities_shape(db))