"""services/staged/axis_label_confidence_matrix/logic.py

Data/computation layer for the axis‑label confidence matrix service.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpLlmAxisScore

# Allowed axis names (as documented)
_ALLOWED_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


def _median(values: List[float]) -> float:
    """Return the median of a non‑empty list of numbers."""
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    mid = n // 2
    if n % 2:
        return float(sorted_vals[mid])
    return float((sorted_vals[mid - 1] + sorted_vals[mid]) / 2.0)


def axis_label_confidence_matrix(db: Session) -> Dict[str, Any]:
    """
    Build the confidence matrix.

    Returns a dict with:
        generated_at: ISO‑8601 timestamp,
        matrix: list of per‑label stats,
        axes: list of distinct axis names present,
        totals: {"rows": int, "servers": int}
    """
    # Pull the needed columns for all allowed axes
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.server_id,
        )
        .where(McpLlmAxisScore.axis_name.in_(_ALLOWED_AXES))
    ).all()

    # Group by (axis_name, label, label_index)
    groups: Dict[
        tuple[str, str | None, int | None],
        List[float],
    ] = defaultdict(list)
    server_ids = set()
    for axis_name, label, label_index, p_top, server_id in rows:
        key = (axis_name, label, label_index)
        groups[key].append(float(p_top))
        server_ids.add(server_id)

    matrix: List[Dict[str, Any]] = []
    axes_set = set()

    for (axis_name, label, label_index), p_tops in groups.items():
        count = len(p_tops)
        p_top_mean = sum(p_tops) / count
        p_top_min = min(p_tops)
        p_top_max = max(p_tops)
        p_top_median = _median(p_tops)

        matrix.append(
            {
                "axis_name": axis_name,
                "label": label,
                "label_index": label_index,
                "count": count,
                "p_top_mean": p_top_mean,
                "p_top_median": p_top_median,
                "p_top_min": p_top_min,
                "p_top_max": p_top_max,
            }
        )
        axes_set.add(axis_name)

    result: Dict[str, Any] = {
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "matrix": matrix,
        "axes": sorted(axes_set),
        "totals": {"rows": len(rows), "servers": len(server_ids)},
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Build an in‑memory SQLite DB that mirrors the real models
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    Base.metadata.create_all(bind=engine)

    def override_get_session():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.dependency_overrides[get_session] = override_get_session

    # Seed data: three rows for the same axis/label with known p_top values
    with TestingSessionLocal() as db:
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id=1,
                    axis_name="overall_risk",
                    label="high",
                    label_index=2,
                    model_version="v1",
                    p_top=0.7,
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id=2,
                    axis_name="overall_risk",
                    label="high",
                    label_index=2,
                    model_version="v1",
                    p_top=0.9,
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id=3,
                    axis_name="overall_risk",
                    label="high",
                    label_index=2,
                    model_version="v1",
                    p_top=0.8,
                ),
            ]
        )
        db.commit()

    # Execute the logic
    with TestingSessionLocal() as db:
        out = axis_label_confidence_matrix(db)

    # Assertions matching the contract expectations
    assert out["totals"]["rows"] == 3, "row count mismatch"
    assert out["totals"]["servers"] == 3, "server count mismatch"
    # Find the seeded entry
    entry = next(
        (
            e
            for e in out["matrix"]
            if e["axis_name"] == "overall_risk"
            and e["label"] == "high"
            and e["label_index"] == 2
        ),
        None,
    )
    assert entry is not None, "seeded axis/label entry missing"
    assert entry["count"] == 3, "seeded count mismatch"
    # Median of [0.7,0.8,0.9] is 0.8
    assert abs(entry["p_top_median"] - 0.8) < 1e-9, "median mismatch"
    # Ensure every entry has count >= 1
    assert all(e["count"] >= 1 for e in out["matrix"]), "found entry with count < 1"

    print("PASS")