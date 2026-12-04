"""logic.py -- data/computation for the axis_label_consistency_audit service.

Provides a pure function that aggregates label consistency metrics over the
real McpLlmAxisScore table.  The function can be exercised directly in tests
or via a FastAPI router.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def axis_label_consistency_report(db: Session) -> Dict[str, Any]:
    """Return consistency metrics for each LLM axis.

    The result shape matches the contract expected by the router:

    {
        "axes": [
            {
                "axis_name": str,
                "distinct_labels": int,
                "modal_label": str | None,
                "modal_share": float,
                "distinct_label_index": int,
                "out_of_range_rows": int,
            },
            ...
        ],
        "total_rows": int,
        "inconsistent_axes": List[str],
    }
    """
    rows = db.execute(select(McpLlmAxisScore)).scalars().all()
    total_rows = len(rows)

    # aggregate per axis
    agg: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "label_counts": defaultdict(int),
            "label_index_set": set(),
            "out_of_range_rows": 0,
            "row_count": 0,
        }
    )

    for r in rows:
        axis = r.axis_name
        stats = agg[axis]
        stats["row_count"] += 1

        # label handling (ignore NULLs for distinct count)
        if r.label is not None:
            stats["label_counts"][r.label] += 1

        # label_index handling
        if r.label_index is not None:
            stats["label_index_set"].add(r.label_index)
            if not (0 <= r.label_index <= 6):
                stats["out_of_range_rows"] += 1

    axes_out: List[Dict[str, Any]] = []
    inconsistent_axes: List[str] = []

    for axis_name, stats in agg.items():
        label_counts = stats["label_counts"]
        distinct_labels = len(label_counts)

        # modal label and share
        if label_counts:
            modal_label, modal_count = max(label_counts.items(), key=lambda kv: kv[1])
            modal_share = modal_count / stats["row_count"]
        else:
            modal_label = None
            modal_share = 0.0

        distinct_label_index = len(stats["label_index_set"])
        out_of_range = stats["out_of_range_rows"]

        if distinct_labels > 1 or out_of_range > 0:
            inconsistent_axes.append(axis_name)

        axes_out.append(
            {
                "axis_name": axis_name,
                "distinct_labels": distinct_labels,
                "modal_label": modal_label,
                "modal_share": modal_share,
                "distinct_label_index": distinct_label_index,
                "out_of_range_rows": out_of_range,
            }
        )

    return {
        "axes": axes_out,
        "total_rows": total_rows,
        "inconsistent_axes": inconsistent_axes,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Import the Base metadata to create tables in the temporary SQLite DB.
    from app.db import Base

    # In‑memory SQLite engine for the self‑test.
    engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(bind=engine)

    SessionLocal = sessionmaker(bind=engine, future=True)

    # Seed data: 5 rows across two axes.
    with SessionLocal() as session:
        # Axis 1: overall_risk – two different labels.
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id=101,
                    axis_name="overall_risk",
                    label="low",
                    label_index=0,
                    model_version="v1",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id=102,
                    axis_name="overall_risk",
                    label="high",
                    label_index=1,
                    model_version="v1",
                ),
                # Axis 2: auth_strength – three rows, one out‑of‑range index.
                McpLlmAxisScore(
                    id=3,
                    server_id=103,
                    axis_name="auth_strength",
                    label="medium",
                    label_index=2,
                    model_version="v1",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id=104,
                    axis_name="auth_strength",
                    label="medium",
                    label_index=2,
                    model_version="v1",
                ),
                McpLlmAxisScore(
                    id=5,
                    server_id=105,
                    axis_name="auth_strength",
                    label="medium",
                    label_index=9,  # out of 0‑6 range
                    model_version="v1",
                ),
            ]
        )
        session.commit()

        report = axis_label_consistency_report(session)

        # Assertions per the acceptance criteria.
        assert report["total_rows"] == 5, "total_rows mismatch"
        # Find the entry for overall_risk.
        overall = next(ax for ax in report["axes"] if ax["axis_name"] == "overall_risk")
        assert overall["distinct_labels"] == 2, "overall_risk distinct_labels mismatch"
        assert "overall_risk" in report["inconsistent_axes"], "overall_risk not flagged"

        auth = next(ax for ax in report["axes"] if ax["axis_name"] == "auth_strength")
        assert auth["out_of_range_rows"] == 1, "auth_strength out_of_range_rows mismatch"

        print("PASS")