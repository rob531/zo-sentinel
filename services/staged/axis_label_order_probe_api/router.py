"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_label_order_probe

router = APIRouter(prefix="/api", tags=["axis_label_order_probe"])


class ViolationSample(BaseModel):
    server_id: str
    issue: str


class AxisLabelOrderProbeResponse(BaseModel):
    servers_checked: int
    missing_axis_servers: int
    duplicate_axis_rows: int
    label_order_violations: int
    inconsistent_label_servers: int
    violation_samples: list[ViolationSample]


@router.get(
    "/axes/label-order",
    response_model=AxisLabelOrderProbeResponse,
    summary="Report axis label ordering consistency across servers",
)
def get_axis_label_order(
    db: Session = Depends(get_session),
) -> AxisLabelOrderProbeResponse:
    """Delegate to the logic layer and return a structured response."""
    result = axis_label_order_probe(db)
    return AxisLabelOrderProbeResponse(**result)