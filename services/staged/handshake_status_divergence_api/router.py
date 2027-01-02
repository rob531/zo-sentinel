"""HTTP surface for handshake status-divergence reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import status_divergence_summary

router = APIRouter(prefix="/api", tags=["handshake"])


class StatusCombination(BaseModel):
    init_status: int
    tools_status: int
    count: int


class StatusDivergenceResponse(BaseModel):
    total: int
    combinations: list[StatusCombination]
    diverged: int


@router.get("/handshake/status-divergence", response_model=StatusDivergenceResponse)
def get_status_divergence(
    db: Session = Depends(get_session),
) -> StatusDivergenceResponse:
    return StatusDivergenceResponse(**status_divergence_summary(db))