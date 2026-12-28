"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the risk register history API and delegates data access to
`logic.py` through the application database session.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_risk_register_history


router = APIRouter(prefix="/api/risk-register", tags=["risk-register"])


class RiskHistoryRow(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    computed_at: str
    overall_risk: float | None = None


class RiskRegisterHistoryResponse(BaseModel):
    days: int
    count: int
    rows: list[RiskHistoryRow]
    generated_at: str


def _iso8601(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


@router.get("/history", response_model=RiskRegisterHistoryResponse)
def get_history(
    days: int = Query(30),
    server_id: str | None = Query(None),
    limit: int = Query(200),
    db: Session = Depends(get_session),
) -> RiskRegisterHistoryResponse:
    days = max(1, min(days, 365))
    limit = max(1, min(limit, 1000))

    rows = get_risk_register_history(
        db,
        days=days,
        server_id=server_id,
        limit=limit,
    )

    normalized_rows: list[RiskHistoryRow] = []
    for row in rows:
        normalized_rows.append(
            RiskHistoryRow(
                server_id=str(row["server_id"]),
                name=row.get("name"),
                risk_tier=row.get("risk_tier"),
                computed_at=_iso8601(row["computed_at"]),
                overall_risk=(
                    float(row["overall_risk"])
                    if row.get("overall_risk") is not None
                    else None
                ),
            )
        )

    return RiskRegisterHistoryResponse(
        days=days,
        count=len(normalized_rows),
        rows=normalized_rows,
        generated_at=datetime.utcnow().isoformat(),
    )