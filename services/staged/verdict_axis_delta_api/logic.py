from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import get_session
from app.models import McpLlmAxisScore


AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


class AxisDelta(BaseModel):
    axis_name: str
    label: str
    p_top_start: Optional[float]
    p_top_end: Optional[float]
    delta: float
    direction: Literal["up", "down", "flat", "new"]
    escalated: bool
    escalated_to: Optional[str]


class AxisDeltaResponse(BaseModel):
    server_id: str
    days: int
    from_: Optional[str] = Field(default=None, alias="from")
    axes: List[AxisDelta]
    axis_count: int

    class Config:
        allow_population_by_field_name = True


router = APIRouter(prefix="/api")
app = FastAPI(title="Verdict Axis Delta API")


def _timestamp(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _score_value(value) -> Optional[float]:
    if value is None:
        return None
    return float(value)


def _build_axis_delta(
    axis_name: str,
    rows: List[McpLlmAxisScore],
) -> AxisDelta:
    axis_rows = [row for row in rows if row.axis_name == axis_name]
    axis_rows.sort(key=lambda row: row.scored_at)

    start_row = axis_rows[0] if axis_rows else None
    end_row = axis_rows[-1] if axis_rows else None

    start_score = _score_value(start_row.p_top) if start_row is not None else None
    end_score = _score_value(end_row.p_top) if end_row is not None else None

    if start_score is None and end_score is not None:
        delta = 0.0
        direction = "new"
    elif start_score is None or end_score is None:
        delta = 0.0
        direction = "flat"
    else:
        delta = end_score - start_score
        if delta > 0:
            direction = "up"
        elif delta < 0:
            direction = "down"
        else:
            direction = "flat"

    label = ""
    if end_row is not None and end_row.label is not None:
        label = str(end_row.label)
    elif start_row is not None and start_row.label is not None:
        label = str(start_row.label)
    else:
        label = axis_name

    escalated = bool(end_row.escalated) if end_row is not None else False
    escalated_to = (
        str(end_row.escalated_to)
        if end_row is not None and end_row.escalated_to is not None
        else None
    )

    return AxisDelta(
        axis_name=axis_name,
        label=label,
        p_top_start=start_score,
        p_top_end=end_score,
        delta=float(delta),
        direction=direction,
        escalated=escalated,
        escalated_to=escalated_to,
    )


@router.get("/verdict/axis-delta", response_model=AxisDeltaResponse)
def get_axis_delta(
    server_id: str = Query(..., description="MCP server identifier"),
    days: int = Query(14, description="Lookback window in days"),
    session=Depends(get_session),
) -> AxisDeltaResponse:
    normalized_server_id = server_id.strip()
    if not normalized_server_id:
        raise HTTPException(status_code=422, detail="server_id must not be empty")

    normalized_days = min(365, max(1, days))
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=normalized_days)

    rows = (
        session.query(McpLlmAxisScore)
        .filter(
            McpLlmAxisScore.server_id == normalized_server_id,
            McpLlmAxisScore.scored_at >= cutoff,
            McpLlmAxisScore.scored_at <= now,
        )
        .order_by(McpLlmAxisScore.scored_at.asc())
        .all()
    )

    rows = list(rows)
    window_from = rows[0].scored_at if rows else None
    window_to = rows[-1].scored_at if rows else None

    axes = [_build_axis_delta(axis_name, rows) for axis_name in AXIS_NAMES]

    return AxisDeltaResponse(
        server_id=normalized_server_id,
        days=normalized_days,
        from_=_timestamp(window_from),
        axes=axes,
        axis_count=len(axes),
    )


app.include_router(router)


if __name__ == "__main__":
    schema = app.openapi()
    assert "/api/verdict/axis-delta" in schema["paths"], "missing axis-delta route"
    assert "get" in schema["paths"]["/api/verdict/axis-delta"], "missing GET handler"
    print("PASS")