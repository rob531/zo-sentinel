"""HTTP surface for the tool snapshot parameter-name inventory."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_name_inventory

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)


class ParamNameInventoryItem(BaseModel):
    name: str
    tools: int
    servers: int


class ParamNameInventoryResponse(BaseModel):
    total_tools: int
    distinct_params: int
    params: list[ParamNameInventoryItem]
    truncated: bool


@router.get("/param-name-inventory", response_model=ParamNameInventoryResponse)
def get_param_name_inventory(
    db: Session = Depends(get_session),
    limit: int = Query(default=200, ge=1, le=500),
) -> ParamNameInventoryResponse:
    payload = param_name_inventory(db, limit=limit)
    return ParamNameInventoryResponse.model_validate(payload)