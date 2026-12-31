"""HTTP surface for parameter-shape variety analysis."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import summarise_param_shape_variety

router = APIRouter(prefix="/api", tags=["tool_param_shape_variety_api"])


class ParamCount(BaseModel):
    name: str
    count: int


class ParamShapeCount(BaseModel):
    param_names: list[str]
    count: int


class ParamShapeVarietyResponse(BaseModel):
    distinct_param_shapes: int
    tools_without_params: int
    servers: int
    tools: int
    top_params: list[ParamCount]
    shapes: list[ParamShapeCount]


@router.get("/tools/param-shape", response_model=ParamShapeVarietyResponse)
def get_param_shape_variety(
    db: Session = Depends(get_session),
) -> ParamShapeVarietyResponse:
    summary = summarise_param_shape_variety(db)
    return ParamShapeVarietyResponse(**summary)