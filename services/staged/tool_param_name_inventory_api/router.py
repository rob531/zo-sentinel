"""HTTP surface for the tool parameter-name inventory API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_name_inventory

router = APIRouter(prefix="/api", tags=["tool-param-name-inventory"])


class ParamNameInventoryItem(BaseModel):
    name: str
    tool_count: int
    server_count: int
    sample_tools: list[str]


class ParamNameInventoryResponse(BaseModel):
    params: list[ParamNameInventoryItem]
    total_params: int
    total_tools: int
    total_servers: int
    window_days: int


@router.get("/tools/param-names", response_model=ParamNameInventoryResponse)
def get_param_name_inventory(
    db: Session = Depends(get_session),
) -> ParamNameInventoryResponse:
    payload = param_name_inventory(db)
    return ParamNameInventoryResponse.model_validate(payload)