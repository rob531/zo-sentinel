"""logic.py -- the service's data/computation layer.

Computes decision-rule-version statistics from the real app data layer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


REAL_AXIS_NAMES = frozenset(
    {
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    }
)


class DecisionRuleVersionEntry(BaseModel):
    decision_rule_version: str
    score_rows: int
    distinct_servers: int
    model_versions: List[str] = Field(default_factory=list)
    scored_at_min: Optional[str] = None
    scored_at_max: Optional[str] = None


class DecisionRuleVersionReport(BaseModel):
    versions: List[DecisionRuleVersionEntry] = Field(default_factory=list)
    totals: Dict[str, int]
    unexpected_axes: int = 0


def _version_key(value: object) -> str:
    return str(value) if value is not None else "unknown"


def _summarize_rows(
    rows: Iterable[Tuple[object, str, str, str, datetime, datetime]],
) -> Dict[str, object]:
    """Summarize score rows while keeping unexpected axes out of normal metrics."""
    all_versions = set()
    valid_rows: Dict[str, List[Tuple[str, str, datetime, datetime]]] = {}
    unexpected_axes = 0

    for decision_rule_version, axis_name, server_id, model_version, scored_at_min, scored_at_max in rows:
        version = _version_key(decision_rule_version)
        all_versions.add(version)

        if axis_name not in REAL_AXIS_NAMES:
            unexpected_axes += 1
            continue

        valid_rows.setdefault(version, []).append(
            (server_id, model_version, scored_at_min, scored_at_max)
        )

    versions: List[DecisionRuleVersionEntry] = []
    total_score_rows = 0

    for version in sorted(all_versions):
        entries = valid_rows.get(version, [])
        score_rows = len(entries)
        total_score_rows += score_rows

        servers = {row[0] for row in entries if row[0] is not None}
        model_versions = sorted({row[1] for row in entries if row[1] is not None})
        scored_times = [row[2] for row in entries if row[2] is not None]
        scored_times += [row[3] for row in entries if row[3] is not None]

        versions.append(
            DecisionRuleVersionEntry(
                decision_rule_version=version,
                score_rows=score_rows,
                distinct_servers=len(servers),
                model_versions=model_versions,
                scored_at_min=min(scored_times).isoformat() if scored_times else None,
                scored_at_max=max(scored_times).isoformat() if scored_times else None,
            )
        )

    return {
        "versions": [entry.model_dump() for entry in versions],
        "totals": {
            "score_rows": total_score_rows,
            "distinct_versions": len(all_versions),
        },
        "unexpected_axes": unexpected_axes,
    }


def decision_rule_version_report(db: Session) -> Dict[str, object]:
    """Return decision-rule-version statistics from mcp_llm_axis_scores."""
    rows = db.execute(
        select(
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.scored_at,
            McpLlmAxisScore.scored_at,
        )
    ).all()

    normalized = [
        (
            row.decision_rule_version,
            row.axis_name,
            row.server_id,
            row.model_version,
            row.scored_at,
            row.scored_at,
        )
        for row in rows
    ]
    return _summarize_rows(normalized)


# Names used by different service callers are kept as aliases to the same
# single implementation.
build_decision_rule_version_report = decision_rule_version_report
summarize_decision_rule_versions = decision_rule_version_report
get_decision_rule_version_report = decision_rule_version_report


if __name__ == "__main__":
    sample_rows = [
        ("v1", "overall_risk", "server-a", "model-1", datetime(2024, 1, 1), datetime(2024, 1, 1)),
        ("v1", "auth_strength", "server-a", "model-1", datetime(2024, 1, 2), datetime(2024, 1, 2)),
        ("v1", "network_egress", "server-b", "model-2", datetime(2024, 1, 3), datetime(2024, 1, 3)),
        ("v2", "not_an_axis", "server-c", "model-3", datetime(2024, 1, 4), datetime(2024, 1, 4)),
    ]
    report = _summarize_rows(sample_rows)
    assert report["totals"]["distinct_versions"] == 2
    assert report["totals"]["score_rows"] == 3
    assert report["unexpected_axes"] == 1
    assert any(
        version["decision_rule_version"] == "v1"
        and version["score_rows"] == 3
        and version["distinct_servers"] == 2
        for version in report["versions"]
    )
    print("PASS")