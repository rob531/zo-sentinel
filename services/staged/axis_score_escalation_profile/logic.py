"""Axis-score escalation aggregation over the real application database."""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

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


class AxisScoreSummary(BaseModel):
    axis_name: str
    total: int
    escalated: int
    escalation_pct: float


class EscalationTargetSummary(BaseModel):
    value: str
    count: int


class RuleVersionSummary(BaseModel):
    decision_rule_version: str
    total: int
    escalated: int


class EscalationProfile(BaseModel):
    total_scores: int
    by_axis: List[AxisScoreSummary]
    escalated_to: List[EscalationTargetSummary]
    by_rule_version: List[RuleVersionSummary]
    unknown_axis_names: List[str]


def axis_score_escalation_profile(db: Session) -> EscalationProfile:
    """Aggregate real axis scores by axis, escalation target, and rule version."""
    total_scores = int(
        db.execute(
            select(func.count(McpLlmAxisScore.id))
        ).scalar_one()
    )

    axis_rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(McpLlmAxisScore.id),
            func.sum(
                case(
                    (McpLlmAxisScore.escalated.is_(True), 1),
                    else_=0,
                )
            ),
        )
        .group_by(McpLlmAxisScore.axis_name)
    ).all()

    axis_counts: Dict[str, tuple[int, int]] = {}
    unknown_axis_names = set()
    for axis_name, total, escalated in axis_rows:
        if axis_name in AXIS_NAMES:
            axis_counts[axis_name] = (int(total), int(escalated or 0))
        elif axis_name is not None:
            unknown_axis_names.add(str(axis_name))

    by_axis = []
    for axis_name in AXIS_NAMES:
        if axis_name not in axis_counts:
            continue
        total, escalated = axis_counts[axis_name]
        escalation_pct = round((escalated / total) * 100.0, 2) if total else 0.0
        by_axis.append(
            AxisScoreSummary(
                axis_name=axis_name,
                total=total,
                escalated=escalated,
                escalation_pct=escalation_pct,
            )
        )

    target_rows = db.execute(
        select(McpLlmAxisScore.escalated_to, func.count(McpLlmAxisScore.id))
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.escalated_to)
    ).all()

    target_counts: Dict[str, int] = {}
    for value, count in target_rows:
        normalized = "unknown" if value is None else str(value)
        target_counts[normalized] = target_counts.get(normalized, 0) + int(count)

    escalated_to = [
        EscalationTargetSummary(value=value, count=target_counts[value])
        for value in sorted(target_counts)
    ]

    rule_rows = db.execute(
        select(
            McpLlmAxisScore.decision_rule_version,
            func.count(McpLlmAxisScore.id),
            func.sum(
                case(
                    (McpLlmAxisScore.escalated.is_(True), 1),
                    else_=0,
                )
            ),
        )
        .group_by(McpLlmAxisScore.decision_rule_version)
    ).all()

    by_rule_version = [
        RuleVersionSummary(
            decision_rule_version=(
                "unknown" if version is None else str(version)
            ),
            total=int(total),
            escalated=int(escalated or 0),
        )
        for version, total, escalated in sorted(
            rule_rows,
            key=lambda row: (
                "unknown" if row[0] is None else str(row[0]),
            ),
        )
    ]

    return EscalationProfile(
        total_scores=total_scores,
        by_axis=by_axis,
        escalated_to=escalated_to,
        by_rule_version=by_rule_version,
        unknown_axis_names=sorted(unknown_axis_names),
    )


router = APIRouter(prefix="/api")


@router.get(
    "/scores/escalations",
    response_model=EscalationProfile,
    summary="Summarize LLM axis-score escalations",
)
def get_axis_score_escalations(
    db: Session = Depends(get_session),
) -> EscalationProfile:
    return axis_score_escalation_profile(db)


app = FastAPI(title="Axis Score Escalation Profile")
app.include_router(router)


if __name__ == "__main__":
    paths = {
        route.path: route.methods
        for route in app.routes
        if hasattr(route, "methods")
    }
    assert "/api/scores/escalations" in paths
    assert "GET" in paths["/api/scores/escalations"]
    print("PASS")