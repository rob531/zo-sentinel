from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import param_names_mix_report

router = APIRouter(prefix="/api", tags=["tool-snapshots"])


class ParamNameMixItem(BaseModel):
    param_name: str
    snapshots: int
    servers: int
    share: float


class ParamNamesMixResponse(BaseModel):
    total_snapshots: int
    distinct_param_names: int
    names: list[ParamNameMixItem]
    max_servers_for_one_name: int


@router.get(
    "/tool-snapshots/param-names-mix",
    response_model=ParamNamesMixResponse,
)
def get_param_names_mix(
    limit: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_session),
) -> ParamNamesMixResponse:
    report = param_names_mix_report(db, limit=limit)
    return ParamNamesMixResponse(**report)