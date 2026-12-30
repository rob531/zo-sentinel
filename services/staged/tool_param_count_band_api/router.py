"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the staged/active service mount. Thin: injects the real
Session via Depends(get_session) and delegates to logic.py.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import param_count_band

router = APIRouter(prefix="/api", tags=["tool-param-count-band"])


class ParamCountBandQuery(BaseModel):
    server_id: str | None = Field(default=None, min_length=1)


class ParamCountBandItem(BaseModel):
    band: str
    tool_count: int
    server_count: int


class ParamCountBandResponse(BaseModel):
    bands: list[ParamCountBandItem]
    total_tools: int
    total_servers: int


@router.get(
    "/tools/param-count-band",
    response_model=ParamCountBandResponse,
)
def get_param_count_band(
    query: Annotated[ParamCountBandQuery, Query()],
    db: Session = Depends(get_session),
) -> ParamCountBandResponse:
    result = param_count_band(db)
    return ParamCountBandResponse(**result)