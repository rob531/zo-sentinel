"""Logic for the overall risk axis top-drivers service."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


VALID_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)
NON_OVERALL_AXES = VALID_AXES[1:]
HIGH_RISK_LABELS = {"HIGH_RISK", "CAUTION_LIMITED"}

router = APIRouter(prefix="/api/scoring", tags=["scoring"])


class AxisDriver(BaseModel):
    axis: str
    high_mean_p_top: float
    low_mean_p_top: float
    delta: float
    high_count: int


class AxisDriversResponse(BaseModel):
    limit: int
    cohorts: Dict[str, int]
    drivers: List[AxisDriver]


class HealthResponse(BaseModel):
    status: str


def _row_key(row: dict) -> tuple:
    scored_at = row.get("scored_at")
    try:
        row_id = int(row.get("id") or 0)
    except (TypeError, ValueError):
        row_id = 0
    return (
        1 if scored_at is not None else 0,
        str(scored_at or ""),
        row_id,
    )


def _as_float(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def compute_axis_drivers(rows: list[dict], limit: int) -> dict:
    """Compute the strongest non-overall risk-axis differences by cohort."""
    latest: Dict[tuple, dict] = {}
    for row in rows:
        axis = row.get("axis_name")
        server_id = row.get("server_id")
        if axis not in VALID_AXES or server_id is None:
            continue
        key = (server_id, axis)
        current = latest.get(key)
        if current is None or _row_key(row) > _row_key(current):
            latest[key] = row

    overall_rows = {
        server_id: row
        for (server_id, axis), row in latest.items()
        if axis == "overall_risk"
    }

    high_servers = set()
    low_servers = set()
    for server_id, row in overall_rows.items():
        label = str(row.get("label") or "").upper()
        if label in HIGH_RISK_LABELS:
            high_servers.add(server_id)
        else:
            low_servers.add(server_id)

    drivers = []
    for axis in NON_OVERALL_AXES:
        high_values = []
        low_values = []
        for server_id in high_servers:
            value = _as_float(latest.get((server_id, axis), {}).get("p_top"))
            if value is not None:
                high_values.append(value)
        for server_id in low_servers:
            value = _as_float(latest.get((server_id, axis), {}).get("p_top"))
            if value is not None:
                low_values.append(value)

        high_mean = sum(high_values) / len(high_values) if high_values else 0.0
        low_mean = sum(low_values) / len(low_values) if low_values else 0.0
        drivers.append(
            {
                "axis": axis,
                "high_mean_p_top": float(high_mean),
                "low_mean_p_top": float(low_mean),
                "delta": float(high_mean - low_mean),
                "high_count": len(high_values),
            }
        )

    drivers.sort(key=lambda driver: (-driver["delta"], driver["axis"]))
    try:
        requested_limit = max(0, int(limit))
    except (TypeError, ValueError):
        requested_limit = 0

    return {
        "limit": requested_limit,
        "cohorts": {
            "high": len(high_servers),
            "low": len(low_servers),
        },
        "drivers": drivers[:requested_limit],
    }


def fetch_axis_score_rows(db: Session) -> List[dict]:
    """Read valid axis scores joined to the real server registry."""
    result = db.execute(
        select(McpLlmAxisScore, McpServerRegistry.risk_tier)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
        .where(McpLlmAxisScore.axis_name.in_(VALID_AXES))
    ).all()

    rows = []
    for score, risk_tier in result:
        rows.append(
            {
                "id": score.id,
                "server_id": score.server_id,
                "axis_name": score.axis_name,
                "label": score.label,
                "p_top": score.p_top,
                "p_critical": score.p_critical,
                "p_danger": score.p_danger,
                "escalated": score.escalated,
                "scored_at": score.scored_at,
                "risk_tier": risk_tier,
            }
        )
    return rows


@router.get("/axis-top-drivers", response_model=AxisDriversResponse)
def axis_top_drivers(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_session),
) -> dict:
    return compute_axis_drivers(fetch_axis_score_rows(db), limit)


@router.get("/axis-top-drivers/health", response_model=HealthResponse)
def axis_top_drivers_health() -> dict:
    return {"status": "ok"}


if __name__ == "__main__":
    test_rows = []
    test_values = {
        "s-high-1": ("HIGH_RISK", 0.90),
        "s-high-2": ("CAUTION_LIMITED", 0.70),
        "s-low-1": ("LOW_RISK", 0.20),
    }
    for server_id, (label, base) in test_values.items():
        for axis in VALID_AXES:
            test_rows.append(
                {
                    "server_id": server_id,
                    "axis_name": axis,
                    "label": label,
                    "p_top": base if axis == "overall_risk" else 0.50,
                    "scored_at": datetime(2024, 1, 1),
                }
            )
    test_result = compute_axis_drivers(test_rows, 20)
    assert len(test_result["drivers"]) == 6
    assert isinstance(test_result["drivers"][0]["delta"], float)
    assert test_result["cohorts"]["high"] >= 1
    assert test_result["cohorts"]["low"] >= 1
    print("PASS")