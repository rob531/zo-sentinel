"""services/staged/axis_label_index_ordering_api/logic.py

Data/computation layer for the axis_label_index_ordering_api service.
Provides a pure function that queries the real McpLlmAxisScore table and
returns, per allowed axis, the ladder of labels ordered by ``label_index`` with
their occurrence counts.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

# The seven axes that are considered valid for this endpoint.
_ALLOWED_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


def axis_label_index_ordering(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """
    Return a mapping suitable for the API response.

    The result has the shape:
        {
            "axes": [
                {
                    "axis_name": <axis>,
                    "labels": [
                        {"label": <str>, "label_index": <int>, "count": <int>},
                        ...
                    ],
                },
                ...
            ]
        }

    Only rows whose ``axis_name`` is in ``_ALLOWED_AXES`` are considered.
    Labels for each axis are ordered by ``label_index`` ascending.
    """
    stmt = (
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            func.count().label("cnt"),
        )
        .where(McpLlmAxisScore.axis_name.in_(_ALLOWED_AXES))
        .group_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
        )
    )

    rows = db.execute(stmt).all()

    # Aggregate rows per axis
    axis_map: Dict[str, List[Dict[str, object]]] = {}
    for axis_name, label, label_index, cnt in rows:
        axis_entry = axis_map.setdefault(axis_name, [])
        axis_entry.append(
            {
                "label": label,
                "label_index": int(label_index) if label_index is not None else None,
                "count": int(cnt),
            }
        )

    # Sort each axis's label list by label_index
    for labels in axis_map.values():
        labels.sort(key=lambda d: (d["label_index"] is None, d["label_index"]))

    # Build final structure preserving the order of axes as they appear in
    # the allowed set (sorted for deterministic output)
    result = {
        "axes": [
            {"axis_name": axis, "labels": axis_map.get(axis, [])}
            for axis in sorted(_ALLOWED_AXES)
            if axis in axis_map
        ]
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import Base to create tables; Base is defined in app.db
    from app.db import Base

    # In‑memory SQLite for the self‑test
    engine = create_engine(
        "sqlite:///:memory:",
        echo=False,
        future=True,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed data
    with SessionLocal() as sess:
        # overall_risk axis
        sess.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="overall_risk",
                    model_version="v1",
                    server_id=1,
                    label="low",
                    label_index=0,
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="overall_risk",
                    model_version="v1",
                    server_id=2,
                    label="low",
                    label_index=0,
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="overall_risk",
                    model_version="v1",
                    server_id=3,
                    label="low",
                    label_index=0,
                ),
                McpLlmAxisScore(
                    id=4,
                    axis_name="overall_risk",
                    model_version="v1",
                    server_id=4,
                    label="high",
                    label_index=1,
                ),
                McpLlmAxisScore(
                    id=5,
                    axis_name="overall_risk",
                    model_version="v1",
                    server_id=5,
                    label="high",
                    label_index=1,
                ),
                # auth_strength axis
                McpLlmAxisScore(
                    id=6,
                    axis_name="auth_strength",
                    model_version="v1",
                    server_id=6,
                    label="weak",
                    label_index=0,
                ),
                McpLlmAxisScore(
                    id=7,
                    axis_name="auth_strength",
                    model_version="v1",
                    server_id=7,
                    label="strong",
                    label_index=1,
                ),
                McpLlmAxisScore(
                    id=8,
                    axis_name="auth_strength",
                    model_version="v1",
                    server_id=8,
                    label="strong",
                    label_index=1,
                ),
                McpLlmAxisScore(
                    id=9,
                    axis_name="auth_strength",
                    model_version="v1",
                    server_id=9,
                    label="strong",
                    label_index=1,
                ),
                McpLlmAxisScore(
                    id=10,
                    axis_name="auth_strength",
                    model_version="v1",
                    server_id=10,
                    label="strong",
                    label_index=1,
                ),
            ]
        )
        sess.commit()

        # Run the logic
        out = axis_label_index_ordering(sess)

        # Expected structure checks
        assert "axes" in out, "Missing top‑level 'axes' key"
        axes = out["axes"]
        # Only the two axes we seeded should appear
        assert len(axes) == 2, f"Expected 2 axes, got {len(axes)}"

        # Verify ordering and counts for overall_risk
        overall = next(a for a in axes if a["axis_name"] == "overall_risk")
        labels_overall = overall["labels"]
        assert labels_overall[0]["label"] == "low"
        assert labels_overall[0]["label_index"] == 0
        assert labels_overall[0]["count"] == 3
        assert labels_overall[1]["label"] == "high"
        assert labels_overall[1]["label_index"] == 1
        assert labels_overall[1]["count"] == 2

        # Verify ordering and counts for auth_strength
        auth = next(a for a in axes if a["axis_name"] == "auth_strength")
        labels_auth = auth["labels"]
        assert labels_auth[0]["label"] == "weak"
        assert labels_auth[0]["label_index"] == 0
        assert labels_auth[0]["count"] == 1
        assert labels_auth[1]["label"] == "strong"
        assert labels_auth[1]["label_index"] == 1
        assert labels_auth[1]["count"] == 4

        print("PASS")