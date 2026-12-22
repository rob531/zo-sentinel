"""services/staged/axis_confidence_distribution/logic.py

Data/computation layer for the *axis_confidence_distribution* service.

Provides a pure function that operates over a SQLAlchemy ``Session`` and
returns a JSON‑serialisable structure describing confidence bucket counts,
escalation statistics and label metadata per axis.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore
from app.db import get_session  # noqa: F401  (exported for router dependency)


_CANONICAL_ORDER = [
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
]


def axis_confidence_distribution(db: Session) -> Dict[str, Any]:
    """
    Compute confidence‑bucket statistics for each LLM axis.

    Returns a mapping with a generation timestamp and an ``axes`` list ordered
    by the canonical 7‑axis order (unknown axes are appended in alphabetical
    order).  Each axis entry contains:

    * ``axis_name`` – the axis identifier.
    * ``total`` – total number of score rows for the axis.
    * ``buckets`` – ``low``, ``medium`` and ``high`` counts based on ``p_top``.
    * ``escalated`` – count of rows where ``escalated`` is true.
    * ``escalated_to`` – distinct non‑null ``escalated_to`` values.
    * ``labels`` – distinct ``label`` values observed.
    * ``avg_p_top`` – arithmetic mean of ``p_top`` for the axis.
    """
    rows = db.execute(select(McpLlmAxisScore)).scalars().all()

    # aggregate per axis
    agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        axis = r.axis_name or "unknown"
        if axis not in agg:
            agg[axis] = {
                "total": 0,
                "buckets": {"low": 0, "medium": 0, "high": 0},
                "escalated": 0,
                "escalated_to_set": set(),
                "labels_set": set(),
                "p_top_sum": 0.0,
            }

        data = agg[axis]
        data["total"] += 1
        p = r.p_top or 0.0
        data["p_top_sum"] += float(p)

        # bucket classification
        if p < 0.5:
            data["buckets"]["low"] += 1
        elif p < 0.75:
            data["buckets"]["medium"] += 1
        else:
            data["buckets"]["high"] += 1

        # escalation
        if r.escalated:
            data["escalated"] += 1
            if r.escalated_to:
                data["escalated_to_set"].add(r.escalated_to)

        # label collection
        if r.label:
            data["labels_set"].add(r.label)

    # build ordered list
    known_axes = [a for a in _CANONICAL_ORDER if a in agg]
    unknown_axes = sorted([a for a in agg.keys() if a not in _CANONICAL_ORDER])
    ordered_axes = known_axes + unknown_axes

    axes_out: List[Dict[str, Any]] = []
    for axis in ordered_axes:
        d = agg[axis]
        avg = d["p_top_sum"] / d["total"] if d["total"] else 0.0
        axes_out.append(
            {
                "axis_name": axis,
                "total": d["total"],
                "buckets": d["buckets"],
                "escalated": d["escalated"],
                "escalated_to": sorted(d["escalated_to_set"]),
                "labels": sorted(d["labels_set"]),
                "avg_p_top": round(avg, 4),
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "axes": axes_out,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base  # type: ignore

    # In‑memory SQLite for isolated testing
    engine = create_engine("sqlite:///:memory:", future=True, echo=False)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    session = SessionLocal()

    # Seed data: three axes, each with low/medium/high buckets.
    # Add one escalated row on the first axis.
    seed_rows = [
        # overall_risk axis
        McpLlmAxisScore(
            id=1,
            server_id="srv-1",
            axis_name="overall_risk",
            model_version="v1",
            label="low_label",
            p_top=0.4,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=2,
            server_id="srv-2",
            axis_name="overall_risk",
            model_version="v1",
            label="medium_label",
            p_top=0.6,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=3,
            server_id="srv-3",
            axis_name="overall_risk",
            model_version="v1",
            label="high_label",
            p_top=0.8,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=4,
            server_id="srv-4",
            axis_name="overall_risk",
            model_version="v1",
            label="escalated_label",
            p_top=0.9,
            escalated=True,
            escalated_to="teamA",
        ),
        # auth_strength axis
        McpLlmAxisScore(
            id=5,
            server_id="srv-5",
            axis_name="auth_strength",
            model_version="v1",
            label="low_label",
            p_top=0.3,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=6,
            server_id="srv-6",
            axis_name="auth_strength",
            model_version="v1",
            label="medium_label",
            p_top=0.55,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=7,
            server_id="srv-7",
            axis_name="auth_strength",
            model_version="v1",
            label="high_label",
            p_top=0.78,
            escalated=False,
        ),
        # capability_breadth axis
        McpLlmAxisScore(
            id=8,
            server_id="srv-8",
            axis_name="capability_breadth",
            model_version="v1",
            label="low_label",
            p_top=0.45,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=9,
            server_id="srv-9",
            axis_name="capability_breadth",
            model_version="v1",
            label="medium_label",
            p_top=0.65,
            escalated=False,
        ),
        McpLlmAxisScore(
            id=10,
            server_id="srv-10",
            axis_name="capability_breadth",
            model_version="v1",
            label="high_label",
            p_top=0.85,
            escalated=False,
        ),
    ]

    session.add_all(seed_rows)
    session.commit()

    result = axis_confidence_distribution(session)

    # Basic contract assertions
    assert "axes" in result, "response missing 'axes'"
    axes_by_name = {a["axis_name"]: a for a in result["axes"]}

    # Verify bucket counts for overall_risk (high should be 2)
    overall = axes_by_name["overall_risk"]
    assert overall["buckets"]["high"] == 2, "high bucket count mismatch"
    assert overall["escalated"] == 1, "escalated count mismatch"
    assert overall["escalated_to"] == ["teamA"], "escalated_to mismatch"

    # Ensure distinct labels are collected
    expected_labels = sorted(
        {
            "low_label",
            "medium_label",
            "high_label",
            "escalated_label",
        }
    )
    assert sorted(overall["labels"]) == expected_labels, "label set mismatch"

    print("PASS")