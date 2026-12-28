"""router.py -- the service's HTTP surface for handshake status matrices.

Exposes `router` and delegates data access to the service logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import handshake_status_matrix

router = APIRouter(prefix="/api", tags=["handshake"])


class HandshakeStatusPair(BaseModel):
    init_status: int
    tools_status: int
    count: int


class HandshakeStatusTotals(BaseModel):
    rows: int
    init_ok: int
    tools_ok: int
    both_ok: int


class HandshakeStatusMatrixResponse(BaseModel):
    window: int
    pairs: list[HandshakeStatusPair]
    totals: HandshakeStatusTotals


@router.get(
    "/handshake/status-matrix",
    response_model=HandshakeStatusMatrixResponse,
)
def get_handshake_status_matrix(
    db: Session = Depends(get_session),
    limit_rows: int = Query(default=1000, ge=1, le=10000),
) -> HandshakeStatusMatrixResponse:
    result = handshake_status_matrix(db, limit_rows=limit_rows)
    return HandshakeStatusMatrixResponse(
        window=result["window"],
        pairs=result["pairs"],
        totals=result["totals"],
    )