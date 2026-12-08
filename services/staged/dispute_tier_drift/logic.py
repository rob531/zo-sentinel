from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore, McpScoreDispute


_LABEL_SEVERITY = {
    "critical": 100,
    "danger": 90,
    "top": 80,
    "high": 75,
    "elevated": 70,
    "medium": 60,
    "moderate": 55,
    "low": 40,
    "warning": 35,
    "watch": 30,
    "info": 20,
    "informational": 20,
    "minimal": 15,
    "safe": 10,
    "benign": 5,
    "clear": 0,
    "unknown": -1,
}


def _proposed_axis_map(value: Any) -> Dict[str, Optional[str]]:
    """Normalize the JSON proposal without re-encoding the model value."""
    if isinstance(value, Mapping):
        if "axes" in value and isinstance(value["axes"], (Mapping, list, tuple)):
            return _proposed_axis_map(value["axes"])
        result: Dict[str, Optional[str]] = {}
        for axis_name, proposed in value.items():
            if isinstance(proposed, Mapping):
                label = _first_label(proposed)
            elif proposed is None:
                label = None
            else:
                label = str(proposed)
            result[str(axis_name)] = label
        return result

    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        result = {}
        for item in value:
            if not isinstance(item, Mapping):
                continue
            axis_name = _first_value(item, ("axis_name", "axis", "name"))
            if axis_name is None:
                continue
            proposed_label = _first_label(item)
            result[str(axis_name)] = proposed_label
        return result

    return {}


def _first_value(value: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in value:
            return value[key]
    return None


def _first_label(value: Mapping[str, Any]) -> Optional[str]:
    label = _first_value(
        value,
        (
            "proposed_label",
            "label",
            "proposed_overall_risk",
            "risk_tier",
            "risk",
            "value",
        ),
    )
    return None if label is None else str(label)


def _severity(label: Optional[str], label_index: Optional[int]) -> tuple[int, int, str]:
    normalized = (label or "").strip().lower()
    severity = _LABEL_SEVERITY.get(normalized, 50)
    index = int(label_index) if label_index is not None else -1
    return index, severity, normalized


def _current_tier(scores: Sequence[McpLlmAxisScore]) -> Optional[str]:
    if not scores:
        return None
    ranked = max(
        scores,
        key=lambda score: _severity(score.label, score.label_index),
    )
    return ranked.label


def list_tier_drift(db: Session, status: str = "open") -> List[Dict[str, Any]]:
    """List open scoring disputes alongside recomputed current tier labels."""
    disputes = db.execute(
        select(McpScoreDispute)
        .where(McpScoreDispute.status == status)
        .order_by(McpScoreDispute.created_at.desc(), McpScoreDispute.id.desc())
    ).scalars().all()

    result: List[Dict[str, Any]] = []
    for dispute in disputes:
        scores = db.execute(
            select(McpLlmAxisScore)
            .where(McpLlmAxisScore.server_id == dispute.server_id)
            .order_by(
                McpLlmAxisScore.scored_at.desc().nulls_last(),
                McpLlmAxisScore.id.desc(),
            )
            .limit(7)
        ).scalars().all()

        current_by_axis: Dict[str, Optional[str]] = {}
        for score in scores:
            current_by_axis.setdefault(str(score.axis_name), score.label)

        proposed = _proposed_axis_map(dispute.proposed_axes)
        axes = [
            {
                "axis_name": axis_name,
                "proposed_label": proposed_label,
                "current_label": current_by_axis.get(axis_name),
                "agrees": (
                    proposed_label is not None
                    and proposed_label == current_by_axis.get(axis_name)
                ),
            }
            for axis_name, proposed_label in proposed.items()
        ]

        result.append(
            {
                "id": dispute.id,
                "server_id": dispute.server_id,
                "proposed_overall_risk": dispute.proposed_overall_risk,
                "current_tier": _current_tier(scores),
                "axes": axes,
                "reason_category": dispute.reason_category,
                "status": dispute.status,
                "created_at": dispute.created_at,
            }
        )

    return result


def get_tier_drift(db: Session, status: str = "open") -> List[Dict[str, Any]]:
    return list_tier_drift(db, status)


def list_dispute_tier_drift(
    db: Session, status: str = "open"
) -> List[Dict[str, Any]]:
    return list_tier_drift(db, status)


if __name__ == "__main__":
    assert _proposed_axis_map({"tool_poisoning": "critical"}) == {
        "tool_poisoning": "critical"
    }
    assert _proposed_axis_map(
        [{"axis_name": "tool_poisoning", "proposed_label": "danger"}]
    ) == {"tool_poisoning": "danger"}
    print("PASS")