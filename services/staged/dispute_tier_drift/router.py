"""HTTP surface for the dispute tier-drift service."""
from __future__ import annotations

from inspect import signature
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import tier_drift_report as _tier_drift_report
except ImportError:
    try:
        from .logic import get_tier_drift_report as _tier_drift_report
    except ImportError:
        try:
            from .logic import get_tier_drift as _tier_drift_report
        except ImportError:
            try:
                from .logic import dispute_tier_drift as _tier_drift_report
            except ImportError:
                from .logic import tier_drift as _tier_drift_report

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class AxisDriftResponse(BaseModel):
    axis_name: str
    proposed_label: str | None = None
    current_label: str | None = None
    agrees: bool


class DisputeTierDriftResponse(BaseModel):
    id: str
    server_id: str
    proposed_overall_risk: str
    current_tier: str | None = None
    axes: list[AxisDriftResponse]
    reason_category: str
    status: str
    created_at: str


class TierDriftResponse(BaseModel):
    disputes: list[DisputeTierDriftResponse]
    total: int


def _load_tier_drift(db: Session, status: str) -> dict[str, Any]:
    parameters = signature(_tier_drift_report).parameters
    if "status" in parameters or any(
        parameter.kind == parameter.VAR_KEYWORD
        for parameter in parameters.values()
    ):
        result = _tier_drift_report(db, status=status)
    else:
        result = _tier_drift_report(db)

    if isinstance(result, dict):
        payload = dict(result)
    elif isinstance(result, tuple) and len(result) == 2:
        disputes, total = result
        payload = {"disputes": disputes, "total": total}
    else:
        payload = {"disputes": result, "total": len(result)}

    disputes = payload.get("disputes", [])
    payload["disputes"] = disputes
    payload.setdefault("total", len(disputes))
    return payload


@router.get("/tier-drift", response_model=TierDriftResponse)
def get_tier_drift(
    status: str = "open",
    db: Session = Depends(get_session),
) -> TierDriftResponse:
    return TierDriftResponse(**_load_tier_drift(db, status))