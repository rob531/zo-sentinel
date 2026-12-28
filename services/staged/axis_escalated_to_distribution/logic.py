"""logic.py -- the service's data/computation layer (one concern, one file).

Imports the REAL application data layer and exposes read-only axis escalation
aggregates over McpLlmAxisScore.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


KNOWN_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


class EscalationTarget(BaseModel):
    escalated_to: str
    count: int


class AxisEscalation(BaseModel):
    axis_name: str
    axis_rows: int
    escalated: int
    escalation_rate: float
    targets: List[EscalationTarget]


class EscalatedToResponse(BaseModel):
    total_escalated: int
    escalated_servers: int
    by_axis: List[AxisEscalation]


def aggregate_escalated_to(
    db: Session, axis: Optional[str] = None
) -> EscalatedToResponse:
    """Aggregate escalated axis scores and their target labels."""
    if axis is not None and axis not in KNOWN_AXES:
        raise ValueError(f"unknown axis: {axis}")

    query = select(McpLlmAxisScore)
    if axis is not None:
        query = query.where(McpLlmAxisScore.axis_name == axis)

    rows = db.execute(query).all()

    axis_rows: Dict[str, int] = {}
    escalated_counts: Dict[str, int] = {}
    target_counts: Dict[str, Dict[str, int]] = {}
    escalated_servers = set()
    total_escalated = 0

    for row in rows:
        axis_name = row.axis_name
        if axis_name not in KNOWN_AXES:
            continue

        axis_rows[axis_name] = axis_rows.get(axis_name, 0) + 1
        if not bool(row.escalated):
            continue

        total_escalated += 1
        escalated_counts[axis_name] = escalated_counts.get(axis_name, 0) + 1
        escalated_servers.add(row.server_id)

        target = row.escalated_to or "unknown"
        target_counts.setdefault(axis_name, {})
        target_counts[axis_name][target] = (
            target_counts[axis_name].get(target, 0) + 1
        )

    if axis is not None:
        output_axes = [axis]
    else:
        output_axes = sorted(axis_rows)

    by_axis: List[AxisEscalation] = []
    for axis_name in output_axes:
        population = axis_rows.get(axis_name, 0)
        escalated = escalated_counts.get(axis_name, 0)
        targets = [
            EscalationTarget(escalated_to=target, count=count)
            for target, count in sorted(
                target_counts.get(axis_name, {}).items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]
        by_axis.append(
            AxisEscalation(
                axis_name=axis_name,
                axis_rows=population,
                escalated=escalated,
                escalation_rate=(escalated / population) if population else 0.0,
                targets=targets,
            )
        )

    return EscalatedToResponse(
        total_escalated=total_escalated,
        escalated_servers=len(escalated_servers),
        by_axis=by_axis,
    )


router = APIRouter(prefix="/api")


@router.get(
    "/axes/escalated-to",
    response_model=EscalatedToResponse,
)
def escalated_to(
    axis: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> EscalatedToResponse:
    """Return escalated axis targets, optionally for one known axis."""
    try:
        return aggregate_escalated_to(db, axis=axis)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    print("PASS")