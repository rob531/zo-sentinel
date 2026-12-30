"""logic.py -- data/computation layer for axis_critical_probability_histogram_api.

Provides a pure function that aggregates McpLlmAxisScore rows into fixed
p_critical probability bands. Mirrors the exemplar doctrine: imports the real
data layer (app.db / app.models) and uses SQLAlchemy ORM queries only.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session, Base
from app.models import McpLlmAxisScore

# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def axis_critical_probability_histogram(db: Session) -> Dict[str, object]:
    """Return a histogram of rows and distinct server counts per p_critical band.

    The function scans *all* McpLlmAxisScore rows whose ``axis_name`` is one of
    the allowed axes and buckets them into the fixed bands:

        0.0-0.05   → [0.0, 0.05)
        0.05-0.2  → [0.05, 0.2)
        0.2-0.5   → [0.2, 0.5)
        0.5-1.0   → [0.5, 1.0]

    Returns a dict matching the contract:

        {
            "total_rows": int,
            "bands": [
                {"band": str, "rows": int, "server_count": int},
                ...
            ]
        }
    """
    allowed_axes = [
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
        "network_egress",
        "maintainer_trust",
        "exploit_surface",
    ]

    # Define the CASE expression that maps p_critical to a band label.
    band_case = case(
        (McpLlmAxisScore.p_critical < 0.05, "0.0-0.05"),
        (McpLlmAxisScore.p_critical < 0.20, "0.05-0.2"),
        (McpLlmAxisScore.p_critical < 0.50, "0.2-0.5"),
        else_="0.5-1.0",
    ).label("band")

    # Base query: group by band and compute counts.
    agg_stmt = (
        select(
            band_case,
            func.count().label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("server_count"),
        )
        .where(McpLlmAxisScore.axis_name.in_(allowed_axes))
        .group_by(band_case)
    )
    agg_rows = db.execute(agg_stmt).all()

    # Total rows scanned (after axis filter).
    total_stmt = select(func.count()).where(McpLlmAxisScore.axis_name.in_(allowed_axes))
    total_rows = db.execute(total_stmt).scalar_one()

    # Prepare result structure with all bands present.
    band_labels = ["0.0-0.05", "0.05-0.2", "0.2-0.5", "0.5-1.0"]
    band_map: Dict[str, Dict[str, int]] = {
        label: {"band": label, "rows": 0, "server_count": 0} for label in band_labels
    }

    for band, rows, server_cnt in agg_rows:
        band_map[band]["rows"] = int(rows)
        band_map[band]["server_count"] = int(server_cnt)

    result = {
        "total_rows": int(total_rows),
        "bands": [band_map[label] for label in band_labels],
    }
    return result


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # Local in‑memory SQLite for the self‑test; overrides the real DB.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Create an isolated engine and bind the declarative Base.
    test_engine = create_engine("sqlite:///:memory:", echo=False, future=True)
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, future=True)

    # Seed test data covering at least three bands.
    with TestSession() as session:
        rows_to_add: List[McpLlmAxisScore] = [
            McpLlmAxisScore(
                id=1,
                server_id=1,
                axis_name="overall_risk",
                model_version="v1",
                p_critical=0.03,
                p_top=0.0,
                p_danger=0.0,
                probs="{}",
            ),
            McpLlmAxisScore(
                id=2,
                server_id=2,
                axis_name="auth_strength",
                model_version="v1",
                p_critical=0.10,
                p_top=0.0,
                p_danger=0.0,
                probs="{}",
            ),
            McpLlmAxisScore(
                id=3,
                server_id=3,
                axis_name="capability_breadth",
                model_version="v1",
                p_critical=0.30,
                p_top=0.0,
                p_danger=0.0,
                probs="{}",
            ),
            McpLlmAxisScore(
                id=4,
                server_id=4,
                axis_name="data_sensitivity",
                model_version="v1",
                p_critical=0.70,
                p_top=0.0,
                p_danger=0.0,
                probs="{}",
            ),
            McpLlmAxisScore(
                id=5,
                server_id=1,
                axis_name="network_egress",
                model_version="v1",
                p_critical=0.04,
                p_top=0.0,
                p_danger=0.0,
                probs="{}",
            ),
        ]
        session.add_all(rows_to_add)
        session.commit()

        # Run the histogram logic.
        out = axis_critical_probability_histogram(session)

        # Assertions per acceptance criteria.
        assert out["total_rows"] == 5, "total_rows mismatch"
        band_rows_sum = sum(b["rows"] for b in out["bands"])
        assert band_rows_sum == 5, "sum of band rows mismatch"
        expected_bands = {"0.0-0.05", "0.05-0.2", "0.2-0.5", "0.5-1.0"}
        actual_bands = {b["band"] for b in out["bands"]}
        assert expected_bands == actual_bands, "missing or extra bands"

        print("PASS")