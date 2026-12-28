"""HTTP surface for model-version drift reporting."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import model_version_drift

router = APIRouter(
    prefix="/api/axis-scores/model-version-drift",
    tags=["axis-scores"],
)


class VersionDriftItem(BaseModel):
    model_version: str
    adapter_sha256: str | None
    axis_name: str
    rows: int
    servers: int
    avg_p_top: float | None
    escalated_rows: int
    row_share: float
    escalation_rate: float


class DriftTotals(BaseModel):
    rows: int
    servers: int
    versions: int


class ModelVersionDriftResponse(BaseModel):
    days: int
    generated_at: datetime
    versions: list[VersionDriftItem]
    totals: DriftTotals


def _value(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


@router.get("", response_model=ModelVersionDriftResponse)
def get_model_version_drift(
    db: Session = Depends(get_session),
    days: int = Query(30, ge=1),
    axis_name: str | None = Query(None),
) -> ModelVersionDriftResponse:
    result = model_version_drift(db, days=days, axis_name=axis_name)

    totals_data: Any = None
    generated_at: Any = None
    if isinstance(result, dict):
        version_rows = result.get("versions", result.get("drift", []))
        totals_data = result.get("totals")
        generated_at = result.get("generated_at")
    elif isinstance(result, tuple) and len(result) == 2:
        version_rows, totals_data = result
    else:
        version_rows = result

    version_items = [
        VersionDriftItem(
            model_version=str(_value(row, "model_version", "")),
            adapter_sha256=_value(row, "adapter_sha256"),
            axis_name=str(_value(row, "axis_name", "")),
            rows=int(_value(row, "rows", 0) or 0),
            servers=int(_value(row, "servers", 0) or 0),
            avg_p_top=_value(row, "avg_p_top"),
            escalated_rows=int(_value(row, "escalated_rows", 0) or 0),
            row_share=float(_value(row, "row_share", 0) or 0),
            escalation_rate=float(_value(row, "escalation_rate", 0) or 0),
        )
        for row in version_rows
    ]
    version_items.sort(key=lambda item: item.row_share, reverse=True)

    if totals_data is not None:
        totals = DriftTotals(
            rows=int(_value(totals_data, "rows", 0) or 0),
            servers=int(_value(totals_data, "servers", 0) or 0),
            versions=int(_value(totals_data, "versions", 0) or 0),
        )
    else:
        totals = DriftTotals(
            rows=sum(item.rows for item in version_items),
            servers=max((item.servers for item in version_items), default=0),
            versions=len({item.model_version for item in version_items}),
        )

    if generated_at is None:
        generated_at = datetime.now(timezone.utc)
    elif isinstance(generated_at, str):
        generated_at = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))

    return ModelVersionDriftResponse(
        days=days,
        generated_at=generated_at,
        versions=version_items,
        totals=totals,
    )