"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the service spine. The route injects the real app
Session and delegates data access to the service logic.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

try:
    from .logic import dispute_reason_category_outcome_mix
except ImportError:  # pragma: no cover - compatibility with older service logic
    from .logic import reason_category_outcome_mix as dispute_reason_category_outcome_mix


router = APIRouter(prefix="/api", tags=["dispute-reason-category-outcome-mix"])


class ReasonStatusRow(BaseModel):
    reason_category: str
    status: str
    n: int
    servers: int


class ReasonRow(BaseModel):
    reason_category: str
    total: int
    open_count: int
    avg_resolution_hours: float | None


class ReasonOutcomeMixResponse(BaseModel):
    total_disputes: int
    open_count: int
    distinct_submitters: int
    by_reason_status: list[ReasonStatusRow]
    by_reason: list[ReasonRow]
    generated_at: str


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "_asdict"):
        return value._asdict()
    return dict(vars(value))


def _generated_at(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


@router.get(
    "/disputes/reason-outcome-mix",
    response_model=ReasonOutcomeMixResponse,
)
def get_reason_outcome_mix(
    db: Session = Depends(get_session),
) -> ReasonOutcomeMixResponse:
    result = dispute_reason_category_outcome_mix(db)

    if isinstance(result, (tuple, list)) and len(result) == 3:
        by_reason_status, by_reason, totals = result
    else:
        payload = _as_mapping(result)
        by_reason_status = payload.get("by_reason_status", [])
        by_reason = payload.get("by_reason", [])
        totals = payload.get("totals", payload)

    totals = _as_mapping(totals)
    status_rows = [_as_mapping(row) for row in by_reason_status]
    reason_rows = [_as_mapping(row) for row in by_reason]

    generated_at = result.get("generated_at") if isinstance(result, dict) else None
    if generated_at is None:
        generated_at = datetime.utcnow().isoformat()

    return ReasonOutcomeMixResponse(
        total_disputes=int(totals.get("total_disputes", 0)),
        open_count=int(totals.get("open_count", 0)),
        distinct_submitters=int(totals.get("distinct_submitters", 0)),
        by_reason_status=[
            ReasonStatusRow(
                reason_category=str(row.get("reason_category", "unspecified")),
                status=str(row.get("status", "")),
                n=int(row.get("n", 0)),
                servers=int(row.get("servers", 0)),
            )
            for row in status_rows
        ],
        by_reason=[
            ReasonRow(
                reason_category=str(row.get("reason_category", "unspecified")),
                total=int(row.get("total", 0)),
                open_count=int(row.get("open_count", 0)),
                avg_resolution_hours=(
                    float(row["avg_resolution_hours"])
                    if row.get("avg_resolution_hours") is not None
                    else None
                ),
            )
            for row in reason_rows
        ],
        generated_at=_generated_at(generated_at),
    )